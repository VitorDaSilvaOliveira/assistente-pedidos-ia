"""Testa o servidor MCP com um cliente MCP de verdade, conectado em memória."""

from __future__ import annotations

import asyncio
import json

import pytest
from mcp.client.client import Client

from mcp_server import servidor as srv


@pytest.fixture(autouse=True)
def executor_de_teste(executor, monkeypatch):
    monkeypatch.setattr(srv, "_executor", executor)


def _rodar(coro_fn):
    async def _com_cliente():
        async with Client(srv.servidor) as cliente:
            return await coro_fn(cliente)

    return asyncio.run(_com_cliente())


def _texto(resultado) -> str:
    return "".join(c.text for c in resultado.content if c.type == "text")


def test_lista_as_tres_ferramentas():
    resultado = _rodar(lambda c: c.list_tools())
    nomes = {t.name for t in resultado.tools}
    assert nomes == {"consultar_pedido", "verificar_estoque", "listar_pedidos_cliente"}
    for t in resultado.tools:
        assert len(t.description) > 40


def test_schema_de_entrada_tem_tipos():
    resultado = _rodar(lambda c: c.list_tools())
    pedido = next(t for t in resultado.tools if t.name == "consultar_pedido")
    assert pedido.input_schema["properties"]["numero_pedido"]["type"] == "integer"


def test_chama_consultar_pedido():
    resultado = _rodar(lambda c: c.call_tool("consultar_pedido", {"numero_pedido": 1033}))
    assert not resultado.is_error
    assert json.loads(_texto(resultado))["codigo_rastreio"] == "BR930353157"


def test_pedido_inexistente_retorna_erro_mcp():
    resultado = _rodar(lambda c: c.call_tool("consultar_pedido", {"numero_pedido": 9999}))
    assert resultado.is_error
    assert "não encontrado" in _texto(resultado)


def test_chama_verificar_estoque():
    resultado = _rodar(lambda c: c.call_tool("verificar_estoque", {"produto": "fita adesiva"}))
    skus = {p["sku"] for p in json.loads(_texto(resultado))}
    assert skus == {"FT-4850", "FT-4850M"}
