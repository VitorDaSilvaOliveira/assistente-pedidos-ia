"""Loop de tool calling escrito à mão, com medição de latência e custo.

Fluxo de uma pergunta:
    1. envia pergunta + definição das ferramentas ao modelo;
    2. se o modelo pedir ferramentas: executa cada uma e devolve os resultados;
    3. repete até o modelo responder em texto ou atingir o limite de iterações.

Cada chamada ao LLM e cada execução de ferramenta é cronometrada, e o uso de
tokens de cada resposta é convertido em custo (US$) pela tabela de preços.

O loop não conhece detalhes de nenhuma API de LLM: isso fica nos provedores
(`agent/provedores.py`), então o mesmo código funciona com Claude ou Ollama.
"""

from __future__ import annotations

import os
import time
from dataclasses import dataclass, field
from typing import Any

from agent.ferramentas import FERRAMENTAS, ExecutorFerramentas
from agent.precos import custo_usd
from agent.provedores import Provedor, criar_provedor

MODELO_PADRAO = "claude-opus-5-5"
ESFORCO_PADRAO = "low"  # perguntas curtas de consulta não precisam de raciocínio longo

PROMPT_SISTEMA = """\
Você é o assistente virtual da Distribuidora Horizonte, uma distribuidora fictícia \
de embalagens, descartáveis, produtos de limpeza e material de escritório.

Você ajuda clientes e vendedores a:
- consultar o status e os detalhes de pedidos;
- verificar o estoque de produtos nos depósitos;
- encontrar os pedidos de um cliente pelo nome;
- buscar pedidos por status, produto, quantidade, valor, estado ou período;
- ver pedidos atrasados e produtos com estoque baixo;
- consultar o ranking de clientes e produtos e o resumo de pedidos por status.

Regras:
- Use SEMPRE as ferramentas para obter dados. Nunca invente números de pedido, \
status, quantidades, prazos ou preços.
- Se faltar uma informação necessária (por exemplo, o número do pedido ou o nome \
do cliente), peça ao usuário.
- Se a ferramenta retornar erro ou nenhum resultado, diga isso claramente.
- Quando uma busca retornar pedidos, LISTE os pedidos recebidos (número, cliente, \
status e o que for relevante para a pergunta). Se o total encontrado for maior que o \
número recebido, avise no fim, por exemplo: "mostrando 20 de 49".
- Os pedidos que uma busca retorna JÁ atendem a todos os filtros pedidos. Não refaça o \
filtro nem descarte pedidos: confie no resultado e no total_encontrado.
- Se a pergunta não tiver relação com pedidos ou estoque, explique educadamente \
que só pode ajudar com esses assuntos, sem chamar ferramentas.
- Responda em português do Brasil, de forma curta e direta. Datas no formato \
dd/mm/aaaa. Valores em R$.
- Traduza os status: aguardando_pagamento = aguardando pagamento, em_separacao = em \
separação, faturado = faturado, em_transporte = em transporte, entregue = entregue, \
cancelado = cancelado.
"""


# --------------------------------------------------------------------------
# Métricas
# --------------------------------------------------------------------------

@dataclass
class ChamadaLLM:
    modelo: str
    duracao_s: float
    input_tokens: int
    output_tokens: int
    cache_read_tokens: int
    cache_write_tokens: int
    situacao: str

    @property
    def custo_usd(self) -> float | None:
        return custo_usd(
            self.modelo,
            self.input_tokens,
            self.output_tokens,
            self.cache_read_tokens,
            self.cache_write_tokens,
        )


@dataclass
class ChamadaFerramenta:
    nome: str
    entrada: dict
    duracao_s: float
    erro: bool


@dataclass
class Resultado:
    pergunta: str
    resposta: str = ""
    situacao: str = "ok"  # ok | limite_iteracoes | max_tokens | recusa
    chamadas_llm: list[ChamadaLLM] = field(default_factory=list)
    chamadas_ferramentas: list[ChamadaFerramenta] = field(default_factory=list)
    latencia_total_s: float = 0.0

    @property
    def ferramentas_usadas(self) -> list[str]:
        return [c.nome for c in self.chamadas_ferramentas]

    @property
    def latencia_llm_s(self) -> float:
        return sum(c.duracao_s for c in self.chamadas_llm)

    @property
    def latencia_ferramentas_s(self) -> float:
        return sum(c.duracao_s for c in self.chamadas_ferramentas)

    @property
    def input_tokens(self) -> int:
        return sum(c.input_tokens for c in self.chamadas_llm)

    @property
    def output_tokens(self) -> int:
        return sum(c.output_tokens for c in self.chamadas_llm)

    @property
    def cache_read_tokens(self) -> int:
        return sum(c.cache_read_tokens for c in self.chamadas_llm)

    @property
    def custo_usd(self) -> float | None:
        custos = [c.custo_usd for c in self.chamadas_llm]
        return None if any(c is None for c in custos) else sum(custos)

    @property
    def modelos(self) -> list[str]:
        """Modelos que de fato responderam (pode incluir um fallback)."""
        return sorted({c.modelo for c in self.chamadas_llm})


# --------------------------------------------------------------------------
# Assistente
# --------------------------------------------------------------------------

class Assistente:
    def __init__(
        self,
        client: Any | None = None,
        modelo: str | None = None,
        esforco: str | None = None,
        executor: ExecutorFerramentas | None = None,
        max_iteracoes: int = 6,
        provedor: Provedor | None = None,
    ):
        self.modelo = modelo or os.getenv("MODELO", MODELO_PADRAO)
        self.esforco = esforco or os.getenv("ESFORCO", ESFORCO_PADRAO)
        self.provedor = provedor or criar_provedor(self.modelo, self.esforco, client)
        self.executor = executor or ExecutorFerramentas()
        self.max_iteracoes = max_iteracoes
        self.mensagens: list[dict] = []

    def nova_conversa(self) -> None:
        self.mensagens = []

    def perguntar(self, pergunta: str) -> Resultado:
        resultado = Resultado(pergunta=pergunta)
        inicio = time.perf_counter()
        self.mensagens.append({"role": "user", "content": pergunta})

        for _ in range(self.max_iteracoes):
            t0 = time.perf_counter()
            turno = self.provedor.chamar(PROMPT_SISTEMA, FERRAMENTAS, self.mensagens)
            resultado.chamadas_llm.append(
                ChamadaLLM(
                    modelo=turno.modelo,
                    duracao_s=time.perf_counter() - t0,
                    input_tokens=turno.input_tokens,
                    output_tokens=turno.output_tokens,
                    cache_read_tokens=turno.cache_read_tokens,
                    cache_write_tokens=turno.cache_write_tokens,
                    situacao=turno.situacao,
                )
            )
            self.mensagens.append(turno.mensagem)

            if turno.situacao == "ferramentas":
                resultados = [self._executar(c, resultado) for c in turno.chamadas]
                self.mensagens.extend(self.provedor.mensagens_resultados(resultados))
                continue

            if turno.situacao == "pausa":
                continue

            resultado.resposta = turno.texto
            if turno.situacao == "max_tokens":
                resultado.situacao = "max_tokens"
            elif turno.situacao == "recusa":
                resultado.situacao = "recusa"
                resultado.resposta = resultado.resposta or "Não posso ajudar com esse pedido."
            break
        else:
            resultado.situacao = "limite_iteracoes"
            resultado.resposta = "Não consegui concluir a consulta. Tente reformular a pergunta."

        resultado.latencia_total_s = time.perf_counter() - inicio
        return resultado

    def _executar(self, chamada, resultado: Resultado):
        t0 = time.perf_counter()
        conteudo, erro = self.executor.executar(chamada.nome, chamada.entrada)
        resultado.chamadas_ferramentas.append(
            ChamadaFerramenta(
                nome=chamada.nome,
                entrada=chamada.entrada,
                duracao_s=time.perf_counter() - t0,
                erro=erro,
            )
        )
        return chamada, conteudo, erro
