"""Loop de tool calling escrito à mão, com medição de latência e custo.

Fluxo de uma pergunta:
    1. envia pergunta + definição das ferramentas ao modelo;
    2. se stop_reason == "tool_use": executa as ferramentas pedidas e devolve
       os resultados (tool_result) ao modelo;
    3. repete até o modelo responder em texto (end_turn) ou atingir o limite
       de iterações.

Cada chamada ao LLM e cada execução de ferramenta é cronometrada, e o uso de
tokens de cada resposta é convertido em custo (US$) pela tabela de preços.
"""

from __future__ import annotations

import os
import time
from dataclasses import dataclass, field
from typing import Any

import anthropic

from agent.ferramentas import FERRAMENTAS, ExecutorFerramentas
from agent.precos import custo_usd

MODELO_PADRAO = "claude-opus-5-5"
ESFORCO_PADRAO = "low"  # perguntas curtas de consulta não precisam de raciocínio longo

# Modelos que aceitam fallback automático no servidor caso o modelo principal
# recuse uma requisição (o Haiku não tem esse recurso).
MODELOS_COM_FALLBACK = {"claude-opus-5-5", "claude-sonnet-5-5"}
BETA_FALLBACK = "server-side-fallback-2026-07-01"

PROMPT_SISTEMA = """\
Você é o assistente virtual da Distribuidora Horizonte, uma distribuidora fictícia \
de embalagens, descartáveis, produtos de limpeza e material de escritório.

Você ajuda clientes e vendedores a:
- consultar o status e os detalhes de pedidos;
- verificar o estoque de produtos nos depósitos;
- encontrar os pedidos de um cliente pelo nome.

Regras:
- Use SEMPRE as ferramentas para obter dados. Nunca invente números de pedido, \
status, quantidades, prazos ou preços.
- Se faltar uma informação necessária (por exemplo, o número do pedido ou o nome \
do cliente), peça ao usuário.
- Se a ferramenta retornar erro ou nenhum resultado, diga isso claramente.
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
    stop_reason: str | None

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
    ):
        self.client = client or anthropic.Anthropic()
        self.modelo = modelo or os.getenv("MODELO", MODELO_PADRAO)
        self.esforco = esforco or os.getenv("ESFORCO", ESFORCO_PADRAO)
        self.executor = executor or ExecutorFerramentas()
        self.max_iteracoes = max_iteracoes
        self.mensagens: list[dict] = []

    def nova_conversa(self) -> None:
        self.mensagens = []

    # -- uma chamada ao modelo --------------------------------------------
    def _chamar_modelo(self):
        params = dict(
            model=self.modelo,
            max_tokens=16000,
            system=PROMPT_SISTEMA,
            tools=FERRAMENTAS,
            messages=self.mensagens,
            output_config={"effort": self.esforco},
            # Cache automático do prefixo (ferramentas + system + histórico).
            # Só vale a partir de um tamanho mínimo de prompt; veja o README.
            cache_control={"type": "ephemeral"},
        )
        if self.modelo in MODELOS_COM_FALLBACK:
            # Se o modelo recusar por política de segurança, o próprio servidor
            # refaz a requisição em um modelo alternativo ("default" = escolha automática).
            return self.client.beta.messages.create(
                betas=[BETA_FALLBACK], fallbacks="default", **params
            )
        return self.client.messages.create(**params)

    # -- loop principal ----------------------------------------------------
    def perguntar(self, pergunta: str) -> Resultado:
        resultado = Resultado(pergunta=pergunta)
        inicio = time.perf_counter()
        self.mensagens.append({"role": "user", "content": pergunta})

        for _ in range(self.max_iteracoes):
            t0 = time.perf_counter()
            resposta = self._chamar_modelo()
            uso = resposta.usage
            resultado.chamadas_llm.append(
                ChamadaLLM(
                    modelo=resposta.model,  # quem respondeu de fato (pode ser o fallback)
                    duracao_s=time.perf_counter() - t0,
                    input_tokens=uso.input_tokens,
                    output_tokens=uso.output_tokens,
                    cache_read_tokens=uso.cache_read_input_tokens or 0,
                    cache_write_tokens=uso.cache_creation_input_tokens or 0,
                    stop_reason=resposta.stop_reason,
                )
            )

            # Guardamos o conteúdo COMPLETO (inclusive blocos de raciocínio),
            # sem editar: o modelo precisa recebê-lo de volta intacto.
            self.mensagens.append({"role": "assistant", "content": resposta.content})

            if resposta.stop_reason == "tool_use":
                self.mensagens.append(
                    {"role": "user", "content": self._executar_ferramentas(resposta, resultado)}
                )
                continue

            if resposta.stop_reason == "pause_turn":
                continue

            resultado.resposta = _texto(resposta)
            if resposta.stop_reason == "max_tokens":
                resultado.situacao = "max_tokens"
            elif resposta.stop_reason == "refusal":
                resultado.situacao = "recusa"
                resultado.resposta = resultado.resposta or "Não posso ajudar com esse pedido."
            break
        else:
            resultado.situacao = "limite_iteracoes"
            resultado.resposta = (
                "Não consegui concluir a consulta. Tente reformular a pergunta."
            )

        resultado.latencia_total_s = time.perf_counter() - inicio
        return resultado

    def _executar_ferramentas(self, resposta, resultado: Resultado) -> list[dict]:
        """Executa TODAS as ferramentas pedidas e devolve os resultados numa única mensagem."""
        tool_results = []
        for bloco in resposta.content:
            if bloco.type != "tool_use":
                continue
            t0 = time.perf_counter()
            conteudo, erro = self.executor.executar(bloco.name, dict(bloco.input))
            resultado.chamadas_ferramentas.append(
                ChamadaFerramenta(
                    nome=bloco.name,
                    entrada=dict(bloco.input),
                    duracao_s=time.perf_counter() - t0,
                    erro=erro,
                )
            )
            item = {"type": "tool_result", "tool_use_id": bloco.id, "content": conteudo}
            if erro:
                item["is_error"] = True
            tool_results.append(item)
        return tool_results


def _texto(resposta) -> str:
    return "\n".join(b.text for b in resposta.content if b.type == "text").strip()
