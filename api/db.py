"""Acesso ao banco SQLite da distribuidora (camada de dados da API)."""

from __future__ import annotations

import os
import sqlite3
import threading
import unicodedata
from pathlib import Path

from api.seed import popular

RAIZ = Path(__file__).resolve().parent.parent
_trava = threading.Lock()


def caminho_banco() -> Path:
    return Path(os.getenv("DB_PATH", RAIZ / "dados" / "distribuidora.db"))


def garantir_banco(caminho: Path | None = None) -> Path:
    """Cria e popula o banco na primeira execução."""
    caminho = caminho or caminho_banco()
    with _trava:
        if not caminho.exists():
            caminho.parent.mkdir(parents=True, exist_ok=True)
            with sqlite3.connect(caminho) as conn:
                popular(conn)
    return caminho


def recriar_banco() -> Path:
    caminho = caminho_banco()
    caminho.unlink(missing_ok=True)
    return garantir_banco(caminho)


def conectar() -> sqlite3.Connection:
    conn = sqlite3.connect(garantir_banco(), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


# --------------------------------------------------------------------------
# Busca tolerante: ignora acentos, maiúsculas e plural simples ("caixas").
# --------------------------------------------------------------------------

def normalizar(texto: str) -> str:
    sem_acento = unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode()
    return sem_acento.lower()


def _bate(busca: str, *campos: str) -> bool:
    alvo = normalizar(" ".join(campos))
    termos = [t for t in normalizar(busca).split() if t]
    return bool(termos) and all(t in alvo or t.rstrip("s") in alvo for t in termos)


# --------------------------------------------------------------------------
# Consultas
# --------------------------------------------------------------------------

def buscar_pedido(conn: sqlite3.Connection, numero: int) -> dict | None:
    pedido = conn.execute(
        """
        SELECT p.*, c.nome AS cliente, c.cidade, c.uf
        FROM pedidos p JOIN clientes c ON c.id = p.cliente_id
        WHERE p.numero = ?
        """,
        (numero,),
    ).fetchone()
    if pedido is None:
        return None

    itens = conn.execute(
        """
        SELECT i.sku, pr.nome AS produto, i.quantidade, i.preco_unitario
        FROM itens_pedido i JOIN produtos pr ON pr.sku = i.sku
        WHERE i.numero_pedido = ?
        """,
        (numero,),
    ).fetchall()

    itens_dict = [dict(i) for i in itens]
    total = round(sum(i["quantidade"] * i["preco_unitario"] for i in itens_dict), 2)
    resultado = {k: pedido[k] for k in pedido.keys() if k != "cliente_id"}
    resultado.update(itens=itens_dict, valor_total=total)
    return resultado


def buscar_estoque(conn: sqlite3.Connection, busca: str) -> list[dict]:
    produtos = conn.execute("SELECT * FROM produtos ORDER BY sku").fetchall()
    encontrados = [p for p in produtos if _bate(busca, p["sku"], p["nome"], p["categoria"])]

    resultado = []
    for p in encontrados:
        linhas = conn.execute(
            "SELECT deposito, quantidade, reservado FROM estoque WHERE sku = ? ORDER BY deposito",
            (p["sku"],),
        ).fetchall()
        depositos = [
            {
                "deposito": l["deposito"],
                "quantidade": l["quantidade"],
                "reservado": l["reservado"],
                "disponivel": l["quantidade"] - l["reservado"],
            }
            for l in linhas
        ]
        resultado.append(
            {
                **dict(p),
                "disponivel_total": sum(d["disponivel"] for d in depositos),
                "depositos": depositos,
            }
        )
    return resultado


def pedidos_do_cliente(conn: sqlite3.Connection, busca: str, limite: int = 10) -> list[dict]:
    clientes = conn.execute("SELECT * FROM clientes ORDER BY id").fetchall()
    encontrados = [c for c in clientes if _bate(busca, c["nome"])]

    resultado = []
    for c in encontrados:
        pedidos = conn.execute(
            """
            SELECT numero, data_pedido, status, previsao_entrega
            FROM pedidos WHERE cliente_id = ?
            ORDER BY data_pedido DESC, numero DESC LIMIT ?
            """,
            (c["id"], limite),
        ).fetchall()
        resultado.append(
            {
                "cliente": c["nome"],
                "cidade": c["cidade"],
                "uf": c["uf"],
                "pedidos": [dict(p) for p in pedidos],
            }
        )
    return resultado
