"""Testa o loop de tool calling com um cliente FALSO (sem chamar a API paga)."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from agent.assistente import Assistente
from agent.precos import custo_usd
from agent.provedores import BETA_FALLBACK


def _resposta(conteudo, stop_reason, modelo="claude-haiku-5-5", tin=1000, tout=100, cache=0):
    return SimpleNamespace(
        content=conteudo,
        stop_reason=stop_reason,
        model=modelo,
        usage=SimpleNamespace(
            input_tokens=tin,
            output_tokens=tout,
            cache_read_input_tokens=cache,
            cache_creation_input_tokens=0,
        ),
    )


def _tool_use(id_, nome, entrada):
    return SimpleNamespace(type="tool_use", id=id_, name=nome, input=entrada)


def _texto(texto):
    return SimpleNamespace(type="text", text=texto)


class _FakeMessages:
    def __init__(self, dono, endpoint):
        self.dono, self.endpoint = dono, endpoint

    def create(self, **kwargs):
        self.dono.chamadas.append((self.endpoint, kwargs))
        return self.dono.respostas.pop(0)


class FakeClient:
    def __init__(self, respostas):
        self.respostas = list(respostas)
        self.chamadas: list[tuple[str, dict]] = []
        self.messages = _FakeMessages(self, "messages")
        self.beta = SimpleNamespace(messages=_FakeMessages(self, "beta"))


def test_loop_executa_ferramenta_e_devolve_resultado(executor):
    client = FakeClient([
        _resposta([_tool_use("tu_1", "consultar_pedido", {"numero_pedido": 1001})], "tool_use"),
        _resposta([_texto("O pedido 1001 está a caminho.")], "end_turn", tin=1500, tout=40),
    ])
    assistente = Assistente(client=client, modelo="claude-haiku-5-5", executor=executor)

    r = assistente.perguntar("Status do pedido 1001?")

    assert r.resposta == "O pedido 1001 está a caminho."
    assert r.situacao == "ok"
    assert r.ferramentas_usadas == ["consultar_pedido"]
    assert len(r.chamadas_llm) == 2
    assert r.input_tokens == 2500 and r.output_tokens == 140
    assert r.custo_usd == pytest.approx(custo_usd("claude-haiku-5-5", 2500, 140))

    # o resultado da ferramenta volta numa mensagem "user" com o mesmo tool_use_id
    tool_msg = assistente.mensagens[2]
    assert tool_msg["role"] == "user"
    assert tool_msg["content"][0]["tool_use_id"] == "tu_1"
    assert '"numero": 1001' in tool_msg["content"][0]["content"]


def test_varias_ferramentas_na_mesma_resposta_viram_uma_mensagem(executor):
    client = FakeClient([
        _resposta([
            _tool_use("a", "consultar_pedido", {"numero_pedido": 1002}),
            _tool_use("b", "consultar_pedido", {"numero_pedido": 1003}),
        ], "tool_use"),
        _resposta([_texto("ok")], "end_turn"),
    ])
    assistente = Assistente(client=client, modelo="claude-haiku-5-5", executor=executor)
    assistente.perguntar("compare 1002 e 1003")

    resultados = assistente.mensagens[2]["content"]
    assert [x["tool_use_id"] for x in resultados] == ["a", "b"]


def test_erro_da_ferramenta_marca_is_error(executor):
    client = FakeClient([
        _resposta([_tool_use("x", "consultar_pedido", {"numero_pedido": 9999})], "tool_use"),
        _resposta([_texto("Não encontrei esse pedido.")], "end_turn"),
    ])
    assistente = Assistente(client=client, modelo="claude-haiku-5-5", executor=executor)
    r = assistente.perguntar("pedido 9999")

    assert assistente.mensagens[2]["content"][0]["is_error"] is True
    assert r.chamadas_ferramentas[0].erro is True


def test_pergunta_fora_do_escopo_sem_ferramentas(executor):
    client = FakeClient([_resposta([_texto("Só posso ajudar com pedidos e estoque.")], "end_turn")])
    r = Assistente(client=client, modelo="claude-haiku-5-5", executor=executor).perguntar("piada?")
    assert r.ferramentas_usadas == []
    assert len(r.chamadas_llm) == 1


def test_limite_de_iteracoes(executor):
    loop_infinito = [
        _resposta([_tool_use(f"t{i}", "verificar_estoque", {"produto": "fita"})], "tool_use")
        for i in range(3)
    ]
    assistente = Assistente(
        client=FakeClient(loop_infinito), modelo="claude-haiku-5-5", executor=executor, max_iteracoes=3
    )
    r = assistente.perguntar("fita?")
    assert r.situacao == "limite_iteracoes"
    assert len(r.ferramentas_usadas) == 3


def test_opus_usa_fallback_no_servidor_e_haiku_nao(executor):
    client = FakeClient([
        _resposta([_texto("oi")], "end_turn", modelo="claude-opus-5-5"),
        _resposta([_texto("oi")], "end_turn"),
    ])
    Assistente(client=client, modelo="claude-opus-5-5", executor=executor).perguntar("oi")
    Assistente(client=client, modelo="claude-haiku-5-5", executor=executor).perguntar("oi")

    (ep_opus, kw_opus), (ep_haiku, kw_haiku) = client.chamadas
    assert ep_opus == "beta" and kw_opus["betas"] == [BETA_FALLBACK]
    assert kw_opus["fallbacks"] == "default"
    assert ep_haiku == "messages" and "fallbacks" not in kw_haiku


def test_custo_usa_modelo_que_respondeu(executor):
    # se houve fallback, o custo deve usar o preço do modelo que de fato respondeu
    client = FakeClient([_resposta([_texto("oi")], "end_turn", modelo="claude-opus-5", tin=1000, tout=0)])
    r = Assistente(client=client, modelo="claude-opus-5-5", executor=executor).perguntar("oi")
    assert r.modelos == ["claude-opus-5"]
    assert r.custo_usd == pytest.approx(1000 * 5.00 / 1_000_000)


def test_calculo_de_custo():
    # 1M tokens de entrada no Opus 5.5 = US$ 4; 1M de saída = US$ 20
    assert custo_usd("claude-opus-5-5", 1_000_000, 0) == pytest.approx(4.0)
    assert custo_usd("claude-opus-5-5", 0, 1_000_000) == pytest.approx(20.0)
    assert custo_usd("modelo-inexistente", 10, 10) is None
