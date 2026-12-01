from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from agent.ferramentas import ExecutorFerramentas
from api.main import app


@pytest.fixture
def api_client(tmp_path, monkeypatch):
    """API de verdade, com um banco novo em pasta temporária."""
    monkeypatch.setenv("DB_PATH", str(tmp_path / "teste.db"))
    with TestClient(app) as client:
        yield client


@pytest.fixture
def executor(api_client):
    """Executor de ferramentas falando com a API de teste (sem rede)."""
    return ExecutorFerramentas(http=api_client)
