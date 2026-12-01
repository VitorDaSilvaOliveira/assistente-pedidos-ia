"""Gera um banco SQLite com dados FICTÍCIOS de uma distribuidora.

Os dados são determinísticos (semente fixa) para que o benchmark seja
reprodutível: o pedido 1005 é sempre o mesmo em qualquer máquina.
"""

from __future__ import annotations

import random
import sqlite3
from datetime import date, timedelta

SEMENTE = 42
DATA_BASE = date(2026, 11, 1)  # data fixa: nada depende do relógio
PRIMEIRO_PEDIDO = 1001
TOTAL_PEDIDOS = 60

PRODUTOS = [
    # sku, nome, categoria, unidade, preco
    ("CX-403020", "Caixa de papelão 40x30x20 cm", "Embalagens", "un", 3.90),
    ("CX-604040", "Caixa de papelão 60x40x40 cm", "Embalagens", "un", 6.50),
    ("FT-4850", "Fita adesiva transparente 48mm x 50m", "Embalagens", "rolo", 7.20),
    ("FT-4850M", "Fita adesiva marrom 48mm x 50m", "Embalagens", "rolo", 7.40),
    ("PB-BOLHA", "Plástico bolha 1,20 x 100 m", "Embalagens", "rolo", 89.90),
    ("ST-STRETCH", "Filme stretch 500mm x 25 micras", "Embalagens", "rolo", 54.00),
    ("CP-200", "Copo descartável 200 ml (pacote c/ 100)", "Descartáveis", "pct", 6.80),
    ("CP-50", "Copo descartável 50 ml (pacote c/ 100)", "Descartáveis", "pct", 3.10),
    ("GD-PAPEL", "Guardanapo de papel 20x20 (pacote c/ 50)", "Descartáveis", "pct", 2.40),
    ("SC-100L", "Saco de lixo 100 L (pacote c/ 100)", "Limpeza", "pct", 42.00),
    ("DT-5L", "Detergente neutro 5 L", "Limpeza", "galão", 18.90),
    ("PT-INTER", "Papel toalha interfolha (fardo c/ 1000)", "Limpeza", "fardo", 24.50),
    ("PA4-500", "Papel sulfite A4 (resma c/ 500)", "Escritório", "resma", 29.90),
    ("CN-AZUL", "Caneta esferográfica azul (caixa c/ 50)", "Escritório", "cx", 38.00),
    ("ET-ADES", "Etiqueta adesiva 100x50 mm (rolo c/ 1000)", "Escritório", "rolo", 35.00),
]

DEPOSITOS = ["São Paulo/SP", "Belo Horizonte/MG", "Curitiba/PR"]

CLIENTES = [
    # id, nome, cidade, uf
    (1, "Padaria Pão Dourado", "São Paulo", "SP"),
    (2, "Mercado Bom Preço", "Campinas", "SP"),
    (3, "Restaurante Sabor Mineiro", "Belo Horizonte", "MG"),
    (4, "Lanchonete do Zé", "Contagem", "MG"),
    (5, "Hotel Vista Serra", "Curitiba", "PR"),
    (6, "Escritório Contábil Ramos", "Londrina", "PR"),
    (7, "Loja Virtual Casa & Cia", "Santos", "SP"),
    (8, "Clínica Bem Estar", "Uberlândia", "MG"),
    (9, "Gráfica Rápida Express", "Joinville", "SC"),
    (10, "Supermercado Família", "Ribeirão Preto", "SP"),
    (11, "Cafeteria Grão Nobre", "Ponta Grossa", "PR"),
    (12, "Pet Shop Amigo Fiel", "Juiz de Fora", "MG"),
]

STATUS = [
    "aguardando_pagamento",
    "em_separacao",
    "faturado",
    "em_transporte",
    "entregue",
    "cancelado",
]
PESOS_STATUS = [1, 2, 2, 3, 6, 1]
TRANSPORTADORAS = ["TransRápido", "LogSul Cargas", "Expresso Minas"]

ESQUEMA = """
CREATE TABLE produtos (
    sku TEXT PRIMARY KEY,
    nome TEXT NOT NULL,
    categoria TEXT NOT NULL,
    unidade TEXT NOT NULL,
    preco REAL NOT NULL
);
CREATE TABLE estoque (
    sku TEXT NOT NULL REFERENCES produtos(sku),
    deposito TEXT NOT NULL,
    quantidade INTEGER NOT NULL,
    reservado INTEGER NOT NULL,
    PRIMARY KEY (sku, deposito)
);
CREATE TABLE clientes (
    id INTEGER PRIMARY KEY,
    nome TEXT NOT NULL,
    cidade TEXT NOT NULL,
    uf TEXT NOT NULL
);
CREATE TABLE pedidos (
    numero INTEGER PRIMARY KEY,
    cliente_id INTEGER NOT NULL REFERENCES clientes(id),
    data_pedido TEXT NOT NULL,
    status TEXT NOT NULL,
    previsao_entrega TEXT,
    transportadora TEXT,
    codigo_rastreio TEXT
);
CREATE TABLE itens_pedido (
    numero_pedido INTEGER NOT NULL REFERENCES pedidos(numero),
    sku TEXT NOT NULL REFERENCES produtos(sku),
    quantidade INTEGER NOT NULL,
    preco_unitario REAL NOT NULL
);
"""


def popular(conn: sqlite3.Connection) -> None:
    """Cria as tabelas e insere os dados fictícios."""
    rnd = random.Random(SEMENTE)
    conn.executescript(ESQUEMA)

    conn.executemany("INSERT INTO produtos VALUES (?, ?, ?, ?, ?)", PRODUTOS)
    conn.executemany("INSERT INTO clientes VALUES (?, ?, ?, ?)", CLIENTES)

    for sku, *_ in PRODUTOS:
        for deposito in DEPOSITOS:
            # ~15% de chance de o item estar zerado no depósito
            quantidade = 0 if rnd.random() < 0.15 else rnd.randint(5, 800)
            reservado = rnd.randint(0, quantidade // 4) if quantidade else 0
            conn.execute(
                "INSERT INTO estoque VALUES (?, ?, ?, ?)",
                (sku, deposito, quantidade, reservado),
            )

    for i in range(TOTAL_PEDIDOS):
        numero = PRIMEIRO_PEDIDO + i
        cliente_id = rnd.randint(1, len(CLIENTES))
        data_pedido = DATA_BASE + timedelta(days=rnd.randint(0, 29))
        status = rnd.choices(STATUS, weights=PESOS_STATUS)[0]

        previsao = transportadora = rastreio = None
        if status != "cancelado":
            previsao = (data_pedido + timedelta(days=rnd.randint(2, 7))).isoformat()
        if status in ("em_transporte", "entregue"):
            transportadora = rnd.choice(TRANSPORTADORAS)
            rastreio = f"BR{rnd.randint(10**8, 10**9 - 1)}"

        conn.execute(
            "INSERT INTO pedidos VALUES (?, ?, ?, ?, ?, ?, ?)",
            (numero, cliente_id, data_pedido.isoformat(), status, previsao, transportadora, rastreio),
        )

        for produto in rnd.sample(PRODUTOS, k=rnd.randint(1, 4)):
            sku, _, _, _, preco = produto
            conn.execute(
                "INSERT INTO itens_pedido VALUES (?, ?, ?, ?)",
                (numero, sku, rnd.randint(1, 50), preco),
            )

    conn.commit()


if __name__ == "__main__":
    from api.db import caminho_banco, recriar_banco

    recriar_banco()
    print(f"Banco criado em {caminho_banco()}")
