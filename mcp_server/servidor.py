"""Servidor MCP (Model Context Protocol) da Distribuidora Horizonte.

Expõe as mesmas ferramentas do assistente para qualquer cliente MCP
(Claude Desktop, Claude Code, IDEs). A diferença em relação ao `agent/`:

- no `agent/`, NOSSO código controla o loop (chama o modelo, executa as ferramentas);
- aqui, o CLIENTE MCP controla o loop; nós só fornecemos as ferramentas.

O servidor é um adaptador fino na frente da API REST: ele não acessa o banco,
apenas chama a API (a mesma que o agente usa). Por isso a API precisa estar no ar.

Rodar (transporte stdio, que é o usado pelo Claude Desktop/Code):
    python mcp_server/servidor.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field

# Permite rodar como script (python mcp_server/servidor.py) de qualquer pasta.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from mcp.server.mcpserver import MCPServer  # noqa: E402
from mcp.server.mcpserver.exceptions import ToolError  # noqa: E402

from agent.ferramentas import FERRAMENTAS, ExecutorFerramentas  # noqa: E402

DESCRICOES = {f["name"]: f["description"] for f in FERRAMENTAS}
PARAMETROS = {f["name"]: f["input_schema"]["properties"] for f in FERRAMENTAS}

Status = Literal[
    "aguardando_pagamento", "em_separacao", "faturado", "em_transporte", "entregue", "cancelado"
]

servidor = MCPServer(
    name="distribuidora-horizonte",
    instructions=(
        "Ferramentas da Distribuidora Horizonte (empresa fictícia) para consultar pedidos, "
        "estoque e pedidos por cliente, buscar pedidos com filtros, ver atrasos, estoque "
        "baixo e relatórios de vendas. Use sempre as ferramentas em vez de inventar dados."
    ),
    version="0.1.0",
)

_executor: ExecutorFerramentas | None = None


def executor() -> ExecutorFerramentas:
    global _executor
    if _executor is None:
        _executor = ExecutorFerramentas()
    return _executor


def _executar(nome: str, entrada: dict) -> str:
    conteudo, erro = executor().executar(nome, entrada)
    if erro:
        # ToolError = falha prevista: o cliente recebe isError=true COM a mensagem.
        # (Qualquer outra exceção é tratada como crash e a mensagem é escondida.)
        raise ToolError(json.loads(conteudo)["erro"])
    return conteudo


@servidor.tool(description=DESCRICOES["consultar_pedido"])
def consultar_pedido(numero_pedido: int) -> str:
    return _executar("consultar_pedido", {"numero_pedido": numero_pedido})


@servidor.tool(description=DESCRICOES["verificar_estoque"])
def verificar_estoque(produto: str) -> str:
    return _executar("verificar_estoque", {"produto": produto})


@servidor.tool(description=DESCRICOES["listar_pedidos_cliente"])
def listar_pedidos_cliente(cliente: str) -> str:
    return _executar("listar_pedidos_cliente", {"cliente": cliente})


# Ferramentas com filtros opcionais: o tipo `X | None = None` vira um parâmetro
# opcional no schema MCP, e a descrição de cada parâmetro vem de FERRAMENTAS.

def _p(ferramenta: str, parametro: str) -> Field:
    return Field(description=PARAMETROS[ferramenta][parametro]["description"])


@servidor.tool(description=DESCRICOES["buscar_pedidos"])
def buscar_pedidos(
    cliente: Annotated[str | None, _p("buscar_pedidos", "cliente")] = None,
    status: Annotated[Status | None, _p("buscar_pedidos", "status")] = None,
    produto: Annotated[str | None, _p("buscar_pedidos", "produto")] = None,
    quantidade_minima: Annotated[int | None, _p("buscar_pedidos", "quantidade_minima")] = None,
    valor_minimo: Annotated[float | None, _p("buscar_pedidos", "valor_minimo")] = None,
    uf: Annotated[str | None, _p("buscar_pedidos", "uf")] = None,
    data_inicio: Annotated[str | None, _p("buscar_pedidos", "data_inicio")] = None,
    data_fim: Annotated[str | None, _p("buscar_pedidos", "data_fim")] = None,
    limite: Annotated[int | None, _p("buscar_pedidos", "limite")] = None,
) -> str:
    return _executar("buscar_pedidos", {
        "cliente": cliente, "status": status, "produto": produto,
        "quantidade_minima": quantidade_minima, "valor_minimo": valor_minimo, "uf": uf,
        "data_inicio": data_inicio, "data_fim": data_fim, "limite": limite,
    })


@servidor.tool(description=DESCRICOES["listar_pedidos_atrasados"])
def listar_pedidos_atrasados(
    data_referencia: Annotated[
        str | None, _p("listar_pedidos_atrasados", "data_referencia")
    ] = None,
) -> str:
    return _executar("listar_pedidos_atrasados", {"data_referencia": data_referencia})


@servidor.tool(description=DESCRICOES["listar_estoque_baixo"])
def listar_estoque_baixo(
    minimo: Annotated[int | None, _p("listar_estoque_baixo", "minimo")] = None,
    deposito: Annotated[str | None, _p("listar_estoque_baixo", "deposito")] = None,
) -> str:
    return _executar("listar_estoque_baixo", {"minimo": minimo, "deposito": deposito})


@servidor.tool(description=DESCRICOES["ranking_vendas"])
def ranking_vendas(
    agrupar_por: Annotated[Literal["cliente", "produto"], _p("ranking_vendas", "agrupar_por")],
    data_inicio: Annotated[str | None, _p("ranking_vendas", "data_inicio")] = None,
    data_fim: Annotated[str | None, _p("ranking_vendas", "data_fim")] = None,
    limite: Annotated[int | None, _p("ranking_vendas", "limite")] = None,
) -> str:
    return _executar("ranking_vendas", {
        "agrupar_por": agrupar_por, "data_inicio": data_inicio,
        "data_fim": data_fim, "limite": limite,
    })


@servidor.tool(description=DESCRICOES["resumo_pedidos_por_status"])
def resumo_pedidos_por_status(
    data_inicio: Annotated[str | None, _p("resumo_pedidos_por_status", "data_inicio")] = None,
    data_fim: Annotated[str | None, _p("resumo_pedidos_por_status", "data_fim")] = None,
) -> str:
    return _executar("resumo_pedidos_por_status", {"data_inicio": data_inicio, "data_fim": data_fim})


def main() -> None:
    servidor.run()  # stdio


if __name__ == "__main__":
    main()
