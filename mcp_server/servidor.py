"""Servidor MCP (Model Context Protocol) da Distribuidora Horizonte.

Expõe as mesmas 3 ferramentas do assistente para qualquer cliente MCP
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

# Permite rodar como script (python mcp_server/servidor.py) de qualquer pasta.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from mcp.server.mcpserver import MCPServer  # noqa: E402
from mcp.server.mcpserver.exceptions import ToolError  # noqa: E402

from agent.ferramentas import FERRAMENTAS, ExecutorFerramentas  # noqa: E402

DESCRICOES = {f["name"]: f["description"] for f in FERRAMENTAS}

servidor = MCPServer(
    name="distribuidora-horizonte",
    instructions=(
        "Ferramentas da Distribuidora Horizonte (empresa fictícia) para consultar pedidos, "
        "estoque e pedidos por cliente. Use sempre as ferramentas em vez de inventar dados."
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


def main() -> None:
    servidor.run()  # stdio


if __name__ == "__main__":
    main()
