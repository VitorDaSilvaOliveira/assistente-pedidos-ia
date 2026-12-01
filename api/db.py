"""Acesso ao banco SQLite da distribuidora (camada de dados da API)."""

from __future__ import annotations

import os
import sqlite3
import threading
import unicodedata
from datetime import date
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


# --------------------------------------------------------------------------
# Buscas com filtros e relatórios
# --------------------------------------------------------------------------

STATUS = (
    "aguardando_pagamento",
    "em_separacao",
    "faturado",
    "em_transporte",
    "entregue",
    "cancelado",
)


def _todos_pedidos(conn: sqlite3.Connection) -> list[dict]:
    """Todos os pedidos (mais recentes primeiro), já com cliente, itens e valor total."""
    pedidos = conn.execute(
        """
        SELECT p.numero, p.data_pedido, p.status, p.previsao_entrega,
               c.nome AS cliente, c.uf
        FROM pedidos p JOIN clientes c ON c.id = p.cliente_id
        ORDER BY p.data_pedido DESC, p.numero DESC
        """
    ).fetchall()
    itens = conn.execute(
        """
        SELECT i.numero_pedido, i.sku, pr.nome AS produto, i.quantidade, i.preco_unitario
        FROM itens_pedido i JOIN produtos pr ON pr.sku = i.sku
        ORDER BY i.rowid
        """
    ).fetchall()

    por_pedido: dict[int, list[dict]] = {}
    for i in itens:
        item = {k: i[k] for k in ("sku", "produto", "quantidade", "preco_unitario")}
        por_pedido.setdefault(i["numero_pedido"], []).append(item)

    resultado = []
    for p in pedidos:
        lista = por_pedido.get(p["numero"], [])
        total = round(sum(i["quantidade"] * i["preco_unitario"] for i in lista), 2)
        resultado.append({**dict(p), "itens": lista, "valor_total": total})
    return resultado


def _no_periodo(data: str, inicio: date | None, fim: date | None) -> bool:
    # Datas ISO (aaaa-mm-dd) podem ser comparadas como texto.
    return (inicio is None or data >= inicio.isoformat()) and (
        fim is None or data <= fim.isoformat()
    )


def buscar_pedidos(
    conn: sqlite3.Connection,
    *,
    cliente: str | None = None,
    status: str | None = None,
    produto: str | None = None,
    quantidade_minima: int | None = None,
    valor_minimo: float | None = None,
    uf: str | None = None,
    data_inicio: date | None = None,
    data_fim: date | None = None,
    limite: int = 20,
) -> dict:
    """Busca pedidos combinando filtros (todos opcionais).

    `quantidade_minima` vale por item: o pedido entra se ALGUM item tiver pelo menos
    essa quantidade. Se `produto` também for informado, só os itens desse produto contam.
    """
    encontrados = []
    for p in _todos_pedidos(conn):
        if cliente is not None and not _bate(cliente, p["cliente"]):
            continue
        if status is not None and p["status"] != status:
            continue
        if uf is not None and p["uf"] != uf.upper():
            continue
        if not _no_periodo(p["data_pedido"], data_inicio, data_fim):
            continue

        itens_alvo = p["itens"]
        if produto is not None:
            itens_alvo = [i for i in itens_alvo if _bate(produto, i["sku"], i["produto"])]
            if not itens_alvo:
                continue
        if quantidade_minima is not None and not any(
            i["quantidade"] >= quantidade_minima for i in itens_alvo
        ):
            continue
        if valor_minimo is not None and p["valor_total"] < valor_minimo:
            continue

        encontrados.append(
            {
                "numero": p["numero"],
                "data_pedido": p["data_pedido"],
                "status": p["status"],
                "previsao_entrega": p["previsao_entrega"],
                "cliente": p["cliente"],
                "uf": p["uf"],
                "itens": [
                    {"sku": i["sku"], "produto": i["produto"], "quantidade": i["quantidade"]}
                    for i in p["itens"]
                ],
                "valor_total": p["valor_total"],
            }
        )

    return {
        "total_encontrado": len(encontrados),
        "exibindo": min(limite, len(encontrados)),
        "pedidos": encontrados[:limite],
    }


def pedidos_atrasados(conn: sqlite3.Connection, data_referencia: date) -> dict:
    """Pedidos ainda não entregues (nem cancelados) com previsão de entrega já vencida."""
    ref = data_referencia.isoformat()
    atrasados = []
    for p in _todos_pedidos(conn):
        previsao = p["previsao_entrega"]
        if p["status"] in ("entregue", "cancelado") or previsao is None or previsao >= ref:
            continue
        atrasados.append(
            {
                "numero": p["numero"],
                "cliente": p["cliente"],
                "status": p["status"],
                "previsao_entrega": previsao,
                "dias_atraso": (data_referencia - date.fromisoformat(previsao)).days,
            }
        )
    atrasados.sort(key=lambda a: (-a["dias_atraso"], a["numero"]))
    return {"data_referencia": ref, "total": len(atrasados), "pedidos": atrasados}


def estoque_baixo(conn: sqlite3.Connection, minimo: int, deposito: str | None = None) -> list[dict]:
    """Produtos com disponível (quantidade - reservado) abaixo do mínimo em algum depósito."""
    linhas = conn.execute(
        """
        SELECT p.sku, p.nome, p.categoria, e.deposito, e.quantidade, e.reservado
        FROM estoque e JOIN produtos p ON p.sku = e.sku
        """
    ).fetchall()
    resultado = []
    for l in linhas:
        disponivel = l["quantidade"] - l["reservado"]
        if disponivel >= minimo:
            continue
        if deposito is not None and not _bate(deposito, l["deposito"]):
            continue
        resultado.append({**dict(l), "disponivel": disponivel})
    resultado.sort(key=lambda r: (r["disponivel"], r["sku"], r["deposito"]))
    return resultado


def ranking_vendas(
    conn: sqlite3.Connection,
    agrupar_por: str,
    data_inicio: date | None = None,
    data_fim: date | None = None,
    limite: int = 10,
) -> dict:
    """Maiores clientes ou produtos por valor vendido. Pedidos cancelados não entram."""
    grupos: dict[str, dict] = {}
    for p in _todos_pedidos(conn):
        if p["status"] == "cancelado" or not _no_periodo(p["data_pedido"], data_inicio, data_fim):
            continue
        if agrupar_por == "cliente":
            linhas = [(p["cliente"], p["itens"])]
        else:
            linhas = [(i["produto"], [i]) for i in p["itens"]]
        for nome, itens in linhas:
            g = grupos.setdefault(nome, {"pedidos": set(), "quantidade": 0, "valor": 0.0})
            g["pedidos"].add(p["numero"])
            for i in itens:
                g["quantidade"] += i["quantidade"]
                g["valor"] += i["quantidade"] * i["preco_unitario"]

    ranking = [
        {
            "nome": nome,
            "pedidos": len(g["pedidos"]),
            "quantidade": g["quantidade"],
            "valor_total": round(g["valor"], 2),
        }
        for nome, g in grupos.items()
    ]
    ranking.sort(key=lambda r: (-r["valor_total"], r["nome"]))
    return {
        "agrupar_por": agrupar_por,
        "data_inicio": data_inicio.isoformat() if data_inicio else None,
        "data_fim": data_fim.isoformat() if data_fim else None,
        "ranking": [{"posicao": n, **r} for n, r in enumerate(ranking[:limite], start=1)],
    }


def resumo_por_status(
    conn: sqlite3.Connection, data_inicio: date | None = None, data_fim: date | None = None
) -> list[dict]:
    """Quantidade de pedidos e valor total em cada status (inclui os status com zero)."""
    resumo = {s: {"pedidos": 0, "valor": 0.0} for s in STATUS}
    for p in _todos_pedidos(conn):
        if _no_periodo(p["data_pedido"], data_inicio, data_fim):
            resumo[p["status"]]["pedidos"] += 1
            resumo[p["status"]]["valor"] += p["valor_total"]
    return [
        {"status": s, "pedidos": r["pedidos"], "valor_total": round(r["valor"], 2)}
        for s, r in resumo.items()
    ]
