"""Teste de CONTRATO: a API em Go responde exatamente igual à API em Python?

Só roda se a variável GO_API_URL estiver definida (a API Go precisa estar no ar):

    cd go && go run . -porta 8001        # em outro terminal
    $env:GO_API_URL="http://localhost:8001"; pytest tests/test_contrato_go.py -v
"""

from __future__ import annotations

import os

import httpx
import pytest
from fastapi.testclient import TestClient

from api.main import app

GO_API_URL = os.getenv("GO_API_URL")
pytestmark = pytest.mark.skipif(not GO_API_URL, reason="defina GO_API_URL para testar a API Go")

ROTAS = (
    ["/saude", "/pedidos/9999"]
    + [f"/pedidos/{n}" for n in range(1001, 1061)]
    + [
        f"/estoque?busca={b}"
        for b in ["fita", "fita adesiva", "caixas papelao", "CX-403020", "limpeza",
                  "Escritório", "luva", "copo 200", "zz"]
    ]
    + [
        f"/pedidos?cliente={c}"
        for c in ["pao dourado", "Hotel Vista Serra", "lanchonete", "ze", "inexistente"]
    ]
    + ["/pedidos?cliente=lanchonete&limite=3"]
    # buscas com filtros e relatórios
    + [
        "/pedidos/busca",
        "/pedidos/busca?limite=50",
        "/pedidos/busca?quantidade_minima=21&limite=50",
        "/pedidos/busca?status=em_transporte&uf=sp",
        "/pedidos/busca?produto=fita&quantidade_minima=40",
        "/pedidos/busca?cliente=lanchonete&status=entregue",
        "/pedidos/busca?valor_minimo=1500.5&data_inicio=2026-11-10&data_fim=2026-11-20",
        "/pedidos/busca?produto=luva",
        "/pedidos/atrasados?data_referencia=2026-11-15",
        "/pedidos/atrasados?data_referencia=2026-12-01",
        "/pedidos/atrasados?data_referencia=2026-10-01",
        "/estoque/baixo",
        "/estoque/baixo?minimo=1",
        "/estoque/baixo?minimo=200&deposito=curitiba",
        "/estoque/baixo?deposito=SP",
        "/relatorios/ranking?agrupar_por=cliente",
        "/relatorios/ranking?agrupar_por=produto&limite=50",
        "/relatorios/ranking?agrupar_por=produto&data_inicio=2026-11-15&data_fim=2026-11-30&limite=3",
        "/relatorios/status",
        "/relatorios/status?data_inicio=2026-11-20",
    ]
)


@pytest.fixture(scope="module")
def python_api(tmp_path_factory):
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("DB_PATH", str(tmp_path_factory.mktemp("db") / "contrato.db"))
        with TestClient(app) as c:
            yield c


@pytest.fixture(scope="module")
def go_api():
    with httpx.Client(base_url=GO_API_URL, timeout=10) as c:
        yield c


@pytest.mark.parametrize("rota", ROTAS)
def test_mesma_resposta(rota, python_api, go_api):
    esperado = python_api.get(rota)
    obtido = go_api.get(rota)
    assert obtido.status_code == esperado.status_code
    assert obtido.json() == esperado.json()


@pytest.mark.parametrize(
    "rota",
    [
        "/estoque?busca=a", "/pedidos?cliente=x", "/pedidos/abc",
        "/pedidos/busca?status=atrasado", "/pedidos/busca?uf=SPP", "/pedidos/busca?cliente=x",
        "/pedidos/busca?quantidade_minima=0", "/pedidos/busca?valor_minimo=-1",
        "/pedidos/busca?data_inicio=ontem", "/pedidos/busca?limite=51",
        "/pedidos/atrasados?data_referencia=2026-13-01", "/estoque/baixo?minimo=-1",
        "/relatorios/ranking", "/relatorios/ranking?agrupar_por=status",
        "/relatorios/status?data_fim=01/11/2026",
    ],
)
def test_validacao_retorna_422(rota, python_api, go_api):
    assert python_api.get(rota).status_code == 422
    assert go_api.get(rota).status_code == 422
