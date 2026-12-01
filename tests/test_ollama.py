"""Testa o provedor Ollama com um servidor Ollama SIMULADO (não precisa instalar nada)."""

from __future__ import annotations

import json

import httpx
import pytest

from agent.assistente import Assistente
from agent.ferramentas import FERRAMENTAS
from agent.provedores import ProvedorOllama, criar_provedor


class OllamaFalso:
    """Responde POST /api/chat com respostas roteirizadas e guarda o que recebeu."""

    def __init__(self, respostas: list[dict]):
        self.respostas = list(respostas)
        self.recebidos: list[dict] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/chat"
        self.recebidos.append(json.loads(request.content))
        return httpx.Response(200, json=self.respostas.pop(0))


def _provedor(falso: OllamaFalso) -> ProvedorOllama:
    http = httpx.Client(base_url="http://ollama", transport=httpx.MockTransport(falso))
    return ProvedorOllama("ollama/qwen3:4b", http=http)


def test_criar_provedor_pelo_prefixo():
    assert isinstance(criar_provedor("ollama/llama3.2:3b", "low"), ProvedorOllama)


def test_converte_ferramentas_para_formato_ollama():
    convertidas = ProvedorOllama.converter_ferramentas(FERRAMENTAS)
    assert [f["function"]["name"] for f in convertidas] == [f["name"] for f in FERRAMENTAS]
    assert convertidas[0]["type"] == "function"
    assert convertidas[0]["function"]["parameters"] == FERRAMENTAS[0]["input_schema"]


def test_loop_completo_com_ollama(executor):
    falso = OllamaFalso([
        {
            "model": "qwen3:4b",
            "message": {
                "role": "assistant",
                "content": "",
                "tool_calls": [
                    {"function": {"name": "consultar_pedido", "arguments": {"numero_pedido": 1033}}}
                ],
            },
            "done_reason": "stop",
            "prompt_eval_count": 800,
            "eval_count": 30,
        },
        {
            "model": "qwen3:4b",
            "message": {"role": "assistant", "content": "Está em transporte: BR930353157."},
            "done_reason": "stop",
            "prompt_eval_count": 1200,
            "eval_count": 25,
        },
    ])
    assistente = Assistente(provedor=_provedor(falso), modelo="ollama/qwen3:4b", executor=executor)

    r = assistente.perguntar("rastreio do pedido 1033?")

    assert r.resposta == "Está em transporte: BR930353157."
    assert r.ferramentas_usadas == ["consultar_pedido"]
    assert r.input_tokens == 2000 and r.output_tokens == 55
    assert r.custo_usd == 0.0

    # 1ª requisição: system + pergunta, ferramentas no formato do Ollama, sem streaming
    primeira = falso.recebidos[0]
    assert primeira["model"] == "qwen3:4b"
    assert primeira["messages"][0]["role"] == "system"
    assert primeira["stream"] is False
    assert primeira["tools"][0]["type"] == "function"

    # 2ª requisição: o resultado da ferramenta volta como mensagem "tool"
    msg_tool = falso.recebidos[1]["messages"][-1]
    assert msg_tool["role"] == "tool"
    assert msg_tool["tool_name"] == "consultar_pedido"
    assert "BR930353157" in msg_tool["content"]


@pytest.mark.parametrize("pensar, esperado", [(None, "ausente"), (False, False), (True, True)])
def test_opcao_think(pensar, esperado, monkeypatch):
    monkeypatch.delenv("OLLAMA_THINK", raising=False)
    falso = OllamaFalso([{"model": "x", "message": {"role": "assistant", "content": "ok"}}])
    http = httpx.Client(base_url="http://ollama", transport=httpx.MockTransport(falso))
    ProvedorOllama("ollama/x", http=http, pensar=pensar).chamar("s", FERRAMENTAS, [])
    assert falso.recebidos[0].get("think", "ausente") == esperado


def test_resposta_cortada_por_tamanho(executor):
    falso = OllamaFalso([
        {"model": "x", "message": {"role": "assistant", "content": "texto..."}, "done_reason": "length"}
    ])
    r = Assistente(provedor=_provedor(falso), modelo="ollama/x", executor=executor).perguntar("oi")
    assert r.situacao == "max_tokens"


def test_ollama_fora_do_ar_gera_erro_http():
    def recusa(request):
        raise httpx.ConnectError("conexão recusada")

    prov = ProvedorOllama(
        "ollama/qwen3:4b",
        http=httpx.Client(base_url="http://ollama", transport=httpx.MockTransport(recusa)),
    )
    with pytest.raises(httpx.ConnectError):
        prov.chamar("sistema", FERRAMENTAS, [{"role": "user", "content": "oi"}])
