"""Provedores de LLM: Claude (API da Anthropic, pago) e Ollama (modelo local, grátis).

Cada provedor traduz o formato de mensagens e de ferramentas da sua API para um
formato comum (`Turno`). Assim, o loop de tool calling em `assistente.py` é um só,
qualquer que seja o modelo.

Escolha pelo nome do modelo:
    claude-opus-5-5, claude-sonnet-5-5, claude-haiku-5-5  -> ProvedorClaude
    ollama/qwen3:4b, ollama/llama3.2:3b, ...              -> ProvedorOllama
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Any, Protocol

import httpx

PREFIXO_OLLAMA = "ollama/"

# Modelos Claude que aceitam fallback automático no servidor caso o modelo
# principal recuse uma requisição (o Haiku não tem esse recurso).
MODELOS_COM_FALLBACK = {"claude-opus-5-5", "claude-sonnet-5-5"}
BETA_FALLBACK = "server-side-fallback-2026-07-01"


@dataclass
class ChamadaPedida:
    """Uma ferramenta que o modelo pediu para executar."""

    id: str
    nome: str
    entrada: dict


@dataclass
class Turno:
    """Resposta de uma chamada ao modelo, já no formato comum."""

    texto: str
    situacao: str  # ferramentas | fim | max_tokens | recusa | pausa
    modelo: str  # modelo que de fato respondeu (usado no cálculo de custo)
    mensagem: dict  # mensagem do assistente, no formato do provedor, para o histórico
    chamadas: list[ChamadaPedida] = field(default_factory=list)
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0


class Provedor(Protocol):
    modelo: str

    def chamar(self, sistema: str, ferramentas: list[dict], mensagens: list[dict]) -> Turno: ...

    def mensagens_resultados(
        self, resultados: list[tuple[ChamadaPedida, str, bool]]
    ) -> list[dict]: ...


# --------------------------------------------------------------------------
# Claude (Anthropic)
# --------------------------------------------------------------------------

class ProvedorClaude:
    def __init__(self, modelo: str, esforco: str, client: Any | None = None):
        if client is None:
            import anthropic  # só exige a chave de API quando o Claude é usado

            client = anthropic.Anthropic()
        self.client = client
        self.modelo = modelo
        self.esforco = esforco
        self.descricao_esforco = esforco

    def chamar(self, sistema: str, ferramentas: list[dict], mensagens: list[dict]) -> Turno:
        params = dict(
            model=self.modelo,
            max_tokens=16000,
            system=sistema,
            tools=ferramentas,
            messages=mensagens,
            output_config={"effort": self.esforco},
            # Cache automático do prefixo (ferramentas + system + histórico).
            # Só vale a partir de um tamanho mínimo de prompt; veja o README.
            cache_control={"type": "ephemeral"},
        )
        if self.modelo in MODELOS_COM_FALLBACK:
            # Se o modelo recusar por política de segurança, o próprio servidor
            # refaz a requisição em um modelo alternativo ("default" = escolha automática).
            resposta = self.client.beta.messages.create(
                betas=[BETA_FALLBACK], fallbacks="default", **params
            )
        else:
            resposta = self.client.messages.create(**params)

        situacao = {
            "tool_use": "ferramentas",
            "max_tokens": "max_tokens",
            "refusal": "recusa",
            "pause_turn": "pausa",
        }.get(resposta.stop_reason, "fim")
        uso = resposta.usage
        return Turno(
            texto="\n".join(b.text for b in resposta.content if b.type == "text").strip(),
            situacao=situacao,
            modelo=resposta.model,
            # Guardamos o conteúdo COMPLETO (inclusive blocos de raciocínio),
            # sem editar: o modelo precisa recebê-lo de volta intacto.
            mensagem={"role": "assistant", "content": resposta.content},
            chamadas=[
                ChamadaPedida(b.id, b.name, dict(b.input))
                for b in resposta.content
                if b.type == "tool_use"
            ],
            input_tokens=uso.input_tokens,
            output_tokens=uso.output_tokens,
            cache_read_tokens=uso.cache_read_input_tokens or 0,
            cache_write_tokens=uso.cache_creation_input_tokens or 0,
        )

    def mensagens_resultados(self, resultados):
        # Claude: TODOS os resultados voltam numa única mensagem "user".
        conteudo = []
        for chamada, texto, erro in resultados:
            item = {"type": "tool_result", "tool_use_id": chamada.id, "content": texto}
            if erro:
                item["is_error"] = True
            conteudo.append(item)
        return [{"role": "user", "content": conteudo}]


# --------------------------------------------------------------------------
# Ollama (modelo local, gratuito)
# --------------------------------------------------------------------------

class ProvedorOllama:
    """Usa a API REST do Ollama (POST /api/chat) com suporte a tools."""

    def __init__(
        self,
        modelo: str,
        http: httpx.Client | None = None,
        base_url: str | None = None,
        pensar: bool | None = None,
    ):
        self.modelo = modelo  # ex.: "ollama/qwen3:4b"
        self.nome_local = modelo.removeprefix(PREFIXO_OLLAMA)
        self.http = http or httpx.Client(
            base_url=base_url or os.getenv("OLLAMA_URL", "http://127.0.0.1:11434"),
            timeout=600.0,  # na CPU, a primeira resposta pode demorar (carregar o modelo)
        )
        # Modelos com raciocínio (ex.: qwen3) "pensam" antes de responder: melhora a
        # escolha em casos difíceis, mas na CPU multiplica a latência. OLLAMA_THINK=false desliga.
        if pensar is None and os.getenv("OLLAMA_THINK"):
            pensar = os.getenv("OLLAMA_THINK", "").lower() in {"1", "true", "sim"}
        self.pensar = pensar
        self.num_ctx = int(os.getenv("OLLAMA_NUM_CTX", "16384"))
        self._contador = 0

    @property
    def descricao_esforco(self) -> str:
        return "padrão" if self.pensar is None else f"think={'on' if self.pensar else 'off'}"

    @staticmethod
    def converter_ferramentas(ferramentas: list[dict]) -> list[dict]:
        """Formato Anthropic (input_schema) -> formato Ollama/OpenAI (function.parameters)."""
        return [
            {
                "type": "function",
                "function": {
                    "name": f["name"],
                    "description": f["description"],
                    "parameters": f["input_schema"],
                },
            }
            for f in ferramentas
        ]

    def chamar(self, sistema: str, ferramentas: list[dict], mensagens: list[dict]) -> Turno:
        corpo = {
            "model": self.nome_local,
            "messages": [{"role": "system", "content": sistema}, *mensagens],
            "tools": self.converter_ferramentas(ferramentas),
            "stream": False,
            # num_ctx: o padrão do Ollama (4096 tokens) não comporta as 8 ferramentas mais
            # o resultado de uma busca grande, e o Ollama CORTA o início da conversa (o
            # prompt de sistema) sem avisar. 16k cabe com folga; só ocupa mais RAM.
            "options": {"temperature": 0, "num_ctx": self.num_ctx},
        }
        if self.pensar is not None:
            corpo["think"] = self.pensar
        resp = self.http.post("/api/chat", json=corpo)
        resp.raise_for_status()
        dados = resp.json()
        mensagem = dados["message"]

        chamadas = []
        for chamada in mensagem.get("tool_calls") or []:
            funcao = chamada["function"]
            self._contador += 1
            chamadas.append(
                ChamadaPedida(
                    id=chamada.get("id") or f"call_{self._contador}",
                    nome=funcao["name"],
                    entrada=dict(funcao.get("arguments") or {}),
                )
            )

        if chamadas:
            situacao = "ferramentas"
        elif dados.get("done_reason") == "length":
            situacao = "max_tokens"
        else:
            situacao = "fim"

        return Turno(
            texto=(mensagem.get("content") or "").strip(),
            situacao=situacao,
            modelo=self.modelo,
            mensagem=mensagem,
            chamadas=chamadas,
            input_tokens=dados.get("prompt_eval_count", 0),
            output_tokens=dados.get("eval_count", 0),
        )

    def mensagens_resultados(self, resultados):
        # Ollama: uma mensagem "tool" por resultado.
        return [
            {"role": "tool", "tool_name": chamada.nome, "content": texto}
            for chamada, texto, _erro in resultados
        ]


def criar_provedor(modelo: str, esforco: str, client: Any | None = None) -> Provedor:
    if modelo.startswith(PREFIXO_OLLAMA):
        return ProvedorOllama(modelo)
    return ProvedorClaude(modelo, esforco, client)
