"""API REST da distribuidora (o "sistema legado" que o assistente consulta).

Rodar:  uvicorn api.main:app --reload
Docs:   http://localhost:8000/docs
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator

from fastapi import Depends, FastAPI, HTTPException, Query

from api import db

app = FastAPI(
    title="Distribuidora Horizonte - API de pedidos e estoque",
    description="API fictícia usada pelo assistente de IA. Todos os dados são inventados.",
    version="0.1.0",
)


def get_conn() -> Iterator[sqlite3.Connection]:
    conn = db.conectar()
    try:
        yield conn
    finally:
        conn.close()


@app.get("/saude")
def saude() -> dict:
    return {"status": "ok"}


@app.get("/pedidos/{numero}")
def consultar_pedido(numero: int, conn: sqlite3.Connection = Depends(get_conn)) -> dict:
    pedido = db.buscar_pedido(conn, numero)
    if pedido is None:
        raise HTTPException(status_code=404, detail=f"Pedido {numero} não encontrado")
    return pedido


@app.get("/pedidos")
def listar_pedidos_cliente(
    cliente: str = Query(..., min_length=2, description="Nome (ou parte do nome) do cliente"),
    limite: int = Query(10, ge=1, le=50),
    conn: sqlite3.Connection = Depends(get_conn),
) -> list[dict]:
    return db.pedidos_do_cliente(conn, cliente, limite)


@app.get("/estoque")
def verificar_estoque(
    busca: str = Query(..., min_length=2, description="Nome, SKU ou categoria do produto"),
    conn: sqlite3.Connection = Depends(get_conn),
) -> list[dict]:
    return db.buscar_estoque(conn, busca)
