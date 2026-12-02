from __future__ import annotations

import json

import httpx
import pytest

from agent.ferramentas import FERRAMENTAS, ExecutorFerramentas


@pytest.mark.parametrize("ferramenta", FERRAMENTAS, ids=lambda f: f["name"])
def test_schema_compativel_com_strict(ferramenta):
    schema = ferramenta["input_schema"]
    assert ferramenta["strict"] is True
    assert schema["additionalProperties"] is False
    assert set(schema["required"]) == set(schema["properties"])
    assert len(ferramenta["description"]) > 40, "descrições boas ajudam o modelo a escolher"


def test_consultar_pedido(executor):
    conteudo, erro = executor.executar("consultar_pedido", {"numero_pedido": 1001})
    assert not erro
    assert json.loads(conteudo)["numero"] == 1001


def test_pedido_inexistente_vira_erro_para_o_modelo(executor):
    conteudo, erro = executor.executar("consultar_pedido", {"numero_pedido": 9999})
    assert erro
    assert "não encontrado" in json.loads(conteudo)["erro"]


def test_busca_sem_resultado_nao_e_erro(executor):
    conteudo, erro = executor.executar("verificar_estoque", {"produto": "luva de latex"})
    assert not erro
    assert json.loads(conteudo) == {"resultado": "nenhum registro encontrado"}


def test_listar_pedidos_cliente(executor):
    conteudo, erro = executor.executar("listar_pedidos_cliente", {"cliente": "Hotel Vista Serra"})
    assert not erro
    assert json.loads(conteudo)[0]["cliente"] == "Hotel Vista Serra"


def test_buscar_pedidos_ignora_filtros_null(executor):
    entrada = {
        "cliente": None, "status": None, "produto": None, "quantidade_minima": 21,
        "valor_minimo": None, "uf": None, "data_inicio": None, "data_fim": None, "limite": 50,
    }
    conteudo, erro = executor.executar("buscar_pedidos", entrada)
    assert not erro
    assert json.loads(conteudo)["total_encontrado"] == 49


@pytest.mark.parametrize("pedido, exibidos", [(None, 10), (50, 20), (3, 3)])
def test_buscar_pedidos_limita_o_que_o_modelo_le(executor, pedido, exibidos):
    conteudo, _ = executor.executar("buscar_pedidos", {"limite": pedido})
    dados = json.loads(conteudo)
    assert dados["total_encontrado"] == 60, "o total continua completo"
    assert len(dados["pedidos"]) == exibidos


def test_resumo_por_status_entrega_total_somado(executor):
    conteudo, _ = executor.executar("resumo_pedidos_por_status", {"data_inicio": None, "data_fim": None})
    dados = json.loads(conteudo)
    assert dados["total_pedidos"] == 60
    assert dados["total_pedidos"] == sum(s["pedidos"] for s in dados["por_status"])


def test_buscar_pedidos_parametro_invalido_vira_erro(executor):
    entrada = {"status": "atrasado"}
    conteudo, erro = executor.executar("buscar_pedidos", entrada)
    assert erro
    assert "inválidos" in json.loads(conteudo)["erro"]


@pytest.mark.parametrize(
    "nome, entrada",
    [
        ("listar_pedidos_atrasados", {"data_referencia": "2026-12-01"}),
        ("listar_estoque_baixo", {"minimo": None, "deposito": "São Paulo"}),
        ("ranking_vendas", {"agrupar_por": "produto", "data_inicio": None, "data_fim": None, "limite": 3}),
        ("resumo_pedidos_por_status", {"data_inicio": None, "data_fim": None}),
    ],
)
def test_ferramentas_de_relatorio(executor, nome, entrada):
    conteudo, erro = executor.executar(nome, entrada)
    assert not erro
    assert json.loads(conteudo)


def test_ferramenta_desconhecida(executor):
    _, erro = executor.executar("apagar_tudo", {})
    assert erro


def test_entrada_invalida(executor):
    _, erro = executor.executar("consultar_pedido", {"numero_pedido": "abc"})
    assert erro


def test_api_fora_do_ar():
    executor = ExecutorFerramentas(http=httpx.Client(base_url="http://127.0.0.1:1", timeout=1))
    conteudo, erro = executor.executar("consultar_pedido", {"numero_pedido": 1001})
    assert erro
    assert "indisponível" in json.loads(conteudo)["erro"]
