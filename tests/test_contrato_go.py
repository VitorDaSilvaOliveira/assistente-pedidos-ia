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


@pytest.mark.parametrize("rota", ["/estoque?busca=a", "/pedidos?cliente=x", "/pedidos/abc"])
def test_validacao_retorna_422(rota, go_api):
    assert go_api.get(rota).status_code == 422
