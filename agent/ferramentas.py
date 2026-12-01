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

# `strict: True` garante que a entrada gerada pelo modelo siga o schema
# exatamente (exige additionalProperties: false e todos os campos em required).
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
]

NOMES_FERRAMENTAS = {f["name"] for f in FERRAMENTAS}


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
            return json.dumps({"resultado": "nenhum registro encontrado"}, ensure_ascii=False), False
        return json.dumps(dados, ensure_ascii=False), False


def _erro(mensagem: str) -> tuple[str, bool]:
    return json.dumps({"erro": mensagem}, ensure_ascii=False), True
