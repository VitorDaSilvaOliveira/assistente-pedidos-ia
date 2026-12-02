"""Ferramentas (tools) que o LLM pode chamar.

Cada ferramenta tem duas partes:
1. a DEFINIÇÃO enviada ao modelo (nome, descrição e JSON Schema dos parâmetros);
2. a EXECUÇÃO, feita por nós: uma chamada HTTP à API da distribuidora.

O modelo nunca acessa o banco diretamente; ele só pede "chame X com Y" e
nós decidimos como (e se) executar.
"""

from __future__ import annotations

import json
import os

import httpx

STATUS = [
    "aguardando_pagamento", "em_separacao", "faturado", "em_transporte", "entregue", "cancelado",
]

# Cada pedido no resultado custa ~115 tokens para o modelo ler. 50 pedidos (~5.800 tokens)
# levavam vários minutos num modelo local na CPU e encarecem cada chamada ao Claude.
# A API aceita até 50; para o modelo, limitamos a 20 e o "total_encontrado" diz o resto.
LIMITE_BUSCA_PADRAO = 10
LIMITE_BUSCA_MAX = 20

# `strict: True` garante que a entrada gerada pelo modelo siga o schema
# exatamente (exige additionalProperties: false e todos os campos em required).
# Filtros opcionais, portanto, aceitam null: "type": ["string", "null"].
FERRAMENTAS: list[dict] = [
    {
        "name": "consultar_pedido",
        "description": (
            "Consulta um pedido pelo número. Retorna status, cliente, data, previsão de "
            "entrega, transportadora, código de rastreio, itens e valor total. Use quando o "
            "usuário informar o número do pedido."
        ),
        "strict": True,
        "input_schema": {
            "type": "object",
            "properties": {
                "numero_pedido": {
                    "type": "integer",
                    "description": "Número do pedido, por exemplo 1005.",
                }
            },
            "required": ["numero_pedido"],
            "additionalProperties": False,
        },
    },
    {
        "name": "verificar_estoque",
        "description": (
            "Busca produtos por nome, SKU ou categoria e retorna o estoque disponível em "
            "cada depósito (São Paulo, Belo Horizonte e Curitiba). 'disponivel' já desconta "
            "o que está reservado para outros pedidos."
        ),
        "strict": True,
        "input_schema": {
            "type": "object",
            "properties": {
                "produto": {
                    "type": "string",
                    "description": "Termo de busca, por exemplo 'fita adesiva' ou 'CX-403020'.",
                }
            },
            "required": ["produto"],
            "additionalProperties": False,
        },
    },
    {
        "name": "listar_pedidos_cliente",
        "description": (
            "Lista os pedidos mais recentes de um cliente (número, data, status e previsão "
            "de entrega), buscando pelo nome ou parte do nome. Use quando o usuário não "
            "souber o número do pedido. Para ver itens e rastreio, chame consultar_pedido "
            "em seguida."
        ),
        "strict": True,
        "input_schema": {
            "type": "object",
            "properties": {
                "cliente": {
                    "type": "string",
                    "description": "Nome ou parte do nome do cliente, por exemplo 'Pão Dourado'.",
                }
            },
            "required": ["cliente"],
            "additionalProperties": False,
        },
    },
    {
        "name": "buscar_pedidos",
        "description": (
            "Busca pedidos de TODOS os clientes combinando filtros: cliente, status, produto, "
            "quantidade mínima de um item, valor mínimo, UF e período. Use para perguntas como "
            "'pedidos em transporte para SP', 'pedidos com mais de 20 unidades de fita' ou "
            "'pedidos acima de R$ 1.000 em novembro'. Passe null nos filtros que não quiser "
            "usar (filtro null = sem restrição; datas null = todo o período). Retorna o total "
            "encontrado e até 'limite' pedidos (mais recentes primeiro), com itens e valor total."
        ),
        "strict": True,
        "input_schema": {
            "type": "object",
            "properties": {
                "cliente": {
                    "type": ["string", "null"],
                    "description": "Nome ou parte do nome do cliente.",
                },
                "status": {
                    "type": ["string", "null"],
                    "enum": [*STATUS, None],
                    "description": "Status exato do pedido.",
                },
                "produto": {
                    "type": ["string", "null"],
                    "description": "Nome ou SKU de um produto que o pedido contém.",
                },
                "quantidade_minima": {
                    "type": ["integer", "null"],
                    "description": (
                        "O pedido entra se algum item tiver PELO MENOS esta quantidade "
                        "(para 'mais de 20', use 21). Com 'produto', vale só para esse produto."
                    ),
                },
                "valor_minimo": {
                    "type": ["number", "null"],
                    "description": "Valor total mínimo do pedido, em R$.",
                },
                "uf": {
                    "type": ["string", "null"],
                    "description": "Sigla do estado do cliente, por exemplo 'SP'.",
                },
                "data_inicio": {
                    "type": ["string", "null"],
                    "description": "Data do pedido a partir de, no formato aaaa-mm-dd.",
                },
                "data_fim": {
                    "type": ["string", "null"],
                    "description": "Data do pedido até, no formato aaaa-mm-dd.",
                },
                "limite": {
                    "type": ["integer", "null"],
                    "description": (
                        f"Máximo de pedidos retornados (1 a {LIMITE_BUSCA_MAX}; padrão "
                        f"{LIMITE_BUSCA_PADRAO}). O total encontrado vem sempre completo."
                    ),
                },
            },
            "required": [
                "cliente", "status", "produto", "quantidade_minima", "valor_minimo",
                "uf", "data_inicio", "data_fim", "limite",
            ],
            "additionalProperties": False,
        },
    },
    {
        "name": "listar_pedidos_atrasados",
        "description": (
            "Lista os pedidos atrasados: ainda não entregues nem cancelados, com a previsão de "
            "entrega anterior à data de referência. Retorna os dias de atraso de cada um, do "
            "mais atrasado para o menos. Use para 'quais pedidos estão atrasados?'."
        ),
        "strict": True,
        "input_schema": {
            "type": "object",
            "properties": {
                "data_referencia": {
                    "type": ["string", "null"],
                    "description": "Data de referência (aaaa-mm-dd). null = hoje.",
                },
            },
            "required": ["data_referencia"],
            "additionalProperties": False,
        },
    },
    {
        "name": "listar_estoque_baixo",
        "description": (
            "Lista produtos com estoque disponível ABAIXO de um mínimo em cada depósito, do "
            "menor para o maior (inclui os zerados). Use para 'o que está acabando?', 'o que "
            "precisa repor em Curitiba?' ou 'quais produtos estão zerados?' (mínimo 1)."
        ),
        "strict": True,
        "input_schema": {
            "type": "object",
            "properties": {
                "minimo": {
                    "type": ["integer", "null"],
                    "description": "Lista o que tiver disponível abaixo deste valor. null = 50.",
                },
                "deposito": {
                    "type": ["string", "null"],
                    "description": "Filtra um depósito: 'São Paulo', 'Belo Horizonte' ou 'Curitiba'.",
                },
            },
            "required": ["minimo", "deposito"],
            "additionalProperties": False,
        },
    },
    {
        "name": "ranking_vendas",
        "description": (
            "Ranking dos clientes que mais compraram ou dos produtos mais vendidos, por valor "
            "(R$), com número de pedidos e quantidade. Pedidos cancelados não entram. Use para "
            "'quem são os maiores clientes?' ou 'qual produto mais vende?'. Com as datas null, "
            "considera todo o histórico."
        ),
        "strict": True,
        "input_schema": {
            "type": "object",
            "properties": {
                "agrupar_por": {
                    "type": "string",
                    "enum": ["cliente", "produto"],
                    "description": "Ranking de clientes ou de produtos.",
                },
                "data_inicio": {
                    "type": ["string", "null"],
                    "description": "Considera pedidos a partir desta data (aaaa-mm-dd).",
                },
                "data_fim": {
                    "type": ["string", "null"],
                    "description": "Considera pedidos até esta data (aaaa-mm-dd).",
                },
                "limite": {
                    "type": ["integer", "null"],
                    "description": "Quantas posições retornar (1 a 50; padrão 10).",
                },
            },
            "required": ["agrupar_por", "data_inicio", "data_fim", "limite"],
            "additionalProperties": False,
        },
    },
    {
        "name": "resumo_pedidos_por_status",
        "description": (
            "Conta os pedidos e soma o valor total em cada status (aguardando pagamento, em "
            "separação, faturado, em transporte, entregue, cancelado). Use para 'quantos "
            "pedidos existem?', 'quantos estão em transporte?' ou uma visão geral da operação. "
            "Com as datas null, considera TODOS os pedidos: não pergunte o período ao usuário "
            "se ele não citou um."
        ),
        "strict": True,
        "input_schema": {
            "type": "object",
            "properties": {
                "data_inicio": {
                    "type": ["string", "null"],
                    "description": "Considera pedidos a partir desta data (aaaa-mm-dd).",
                },
                "data_fim": {
                    "type": ["string", "null"],
                    "description": "Considera pedidos até esta data (aaaa-mm-dd).",
                },
            },
            "required": ["data_inicio", "data_fim"],
            "additionalProperties": False,
        },
    },
]

NOMES_FERRAMENTAS = {f["name"] for f in FERRAMENTAS}

# Ferramentas de busca/relatório: todas são um GET com os parâmetros na query string.
# Os parâmetros null são omitidos (a API aplica o padrão).
ROTAS_CONSULTA = {
    "buscar_pedidos": "/pedidos/busca",
    "listar_pedidos_atrasados": "/pedidos/atrasados",
    "listar_estoque_baixo": "/estoque/baixo",
    "ranking_vendas": "/relatorios/ranking",
    "resumo_pedidos_por_status": "/relatorios/status",
}


class ExecutorFerramentas:
    """Executa as ferramentas chamando a API REST da distribuidora."""

    def __init__(self, http: httpx.Client | None = None, base_url: str | None = None):
        self.http = http or httpx.Client(
            # 127.0.0.1 em vez de "localhost": no Windows, "localhost" tenta IPv6 primeiro
            # e só cai para IPv4 depois de ~2 s, o que distorcia a latência das ferramentas.
            base_url=base_url or os.getenv("API_URL", "http://127.0.0.1:8000"),
            timeout=10.0,
        )

    def executar(self, nome: str, entrada: dict) -> tuple[str, bool]:
        """Retorna (conteúdo para o modelo, is_error)."""
        try:
            if nome == "consultar_pedido":
                resp = self.http.get(f"/pedidos/{int(entrada['numero_pedido'])}")
                if resp.status_code == 404:
                    return _erro(f"Pedido {entrada['numero_pedido']} não encontrado.")
            elif nome == "verificar_estoque":
                resp = self.http.get("/estoque", params={"busca": entrada["produto"]})
            elif nome == "listar_pedidos_cliente":
                resp = self.http.get("/pedidos", params={"cliente": entrada["cliente"]})
            elif nome in ROTAS_CONSULTA:
                params = {k: v for k, v in entrada.items() if v is not None}
                if nome == "buscar_pedidos":
                    limite = int(params.get("limite") or LIMITE_BUSCA_PADRAO)
                    params["limite"] = max(1, min(limite, LIMITE_BUSCA_MAX))
                resp = self.http.get(ROTAS_CONSULTA[nome], params=params)
            else:
                return _erro(f"Ferramenta desconhecida: {nome}")

            if resp.status_code == 422:
                return _erro(f"Parâmetros inválidos: {resp.json().get('detail')}")
            resp.raise_for_status()
        except (KeyError, ValueError, TypeError) as exc:
            return _erro(f"Entrada inválida para {nome}: {exc}")
        except httpx.HTTPError as exc:
            return _erro(f"API da distribuidora indisponível ({type(exc).__name__}).")

        dados = resp.json()
        if dados == []:
            return _json({"resultado": "nenhum registro encontrado"}), False
        if nome == "resumo_pedidos_por_status":
            # Modelos pequenos erram somas (o qwen3:4b disse "50 pedidos" somando 60).
            # Entregamos o total pronto: o modelo só precisa ler, não calcular.
            dados = {
                "total_pedidos": sum(s["pedidos"] for s in dados),
                "valor_total": round(sum(s["valor_total"] for s in dados), 2),
                "por_status": dados,
            }
        return _json(dados), False


def _json(dados) -> str:
    # Sem espaços depois de "," e ":": ~7% menos tokens para o modelo ler.
    return json.dumps(dados, ensure_ascii=False, separators=(",", ":"))


def _erro(mensagem: str) -> tuple[str, bool]:
    return _json({"erro": mensagem}), True
