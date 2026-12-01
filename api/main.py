"""API REST da distribuidora (o "sistema legado" que o assistente consulta).

Rodar:  uvicorn api.main:app --reload
Docs:   http://localhost:8000/docs
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from datetime import date
from typing import Literal

from fastapi import Depends, FastAPI, HTTPException, Query

from api import db

Status = Literal[
    "aguardando_pagamento", "em_separacao", "faturado", "em_transporte", "entregue", "cancelado"
]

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


# As rotas /pedidos/busca e /pedidos/atrasados ficam ANTES de /pedidos/{numero}:
# o FastAPI testa as rotas na ordem, e "busca" não é um número.
@app.get("/pedidos/busca")
def buscar_pedidos(
    cliente: str | None = Query(None, min_length=2, description="Nome ou parte do nome do cliente"),
    status: Status | None = Query(None),
    produto: str | None = Query(None, min_length=2, description="Nome ou SKU de um produto do pedido"),
    quantidade_minima: int | None = Query(
        None, ge=1, description="Algum item (do produto, se informado) com pelo menos essa quantidade"
    ),
    valor_minimo: float | None = Query(None, ge=0, description="Valor total mínimo do pedido, em R$"),
    uf: str | None = Query(None, min_length=2, max_length=2, description="UF do cliente, ex.: SP"),
    data_inicio: date | None = Query(None, description="Data do pedido a partir de (aaaa-mm-dd)"),
    data_fim: date | None = Query(None, description="Data do pedido até (aaaa-mm-dd)"),
    limite: int = Query(20, ge=1, le=50),
    conn: sqlite3.Connection = Depends(get_conn),
) -> dict:
    return db.buscar_pedidos(
        conn,
        cliente=cliente,
        status=status,
        produto=produto,
        quantidade_minima=quantidade_minima,
        valor_minimo=valor_minimo,
        uf=uf,
        data_inicio=data_inicio,
        data_fim=data_fim,
        limite=limite,
    )


@app.get("/pedidos/atrasados")
def pedidos_atrasados(
    data_referencia: date | None = Query(None, description="Padrão: hoje (aaaa-mm-dd)"),
    conn: sqlite3.Connection = Depends(get_conn),
) -> dict:
    return db.pedidos_atrasados(conn, data_referencia or date.today())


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


@app.get("/estoque/baixo")
def estoque_baixo(
    minimo: int = Query(50, ge=0, description="Lista o que tiver disponível ABAIXO deste valor"),
    deposito: str | None = Query(None, min_length=2, description="Ex.: 'Curitiba' ou 'SP'"),
    conn: sqlite3.Connection = Depends(get_conn),
) -> list[dict]:
    return db.estoque_baixo(conn, minimo, deposito)


@app.get("/relatorios/ranking")
def ranking_vendas(
    agrupar_por: Literal["cliente", "produto"] = Query(...),
    data_inicio: date | None = Query(None),
    data_fim: date | None = Query(None),
    limite: int = Query(10, ge=1, le=50),
    conn: sqlite3.Connection = Depends(get_conn),
) -> dict:
    return db.ranking_vendas(conn, agrupar_por, data_inicio, data_fim, limite)


@app.get("/relatorios/status")
def resumo_por_status(
    data_inicio: date | None = Query(None),
    data_fim: date | None = Query(None),
    conn: sqlite3.Connection = Depends(get_conn),
) -> list[dict]:
    return db.resumo_por_status(conn, data_inicio, data_fim)
