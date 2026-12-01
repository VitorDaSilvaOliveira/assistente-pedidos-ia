# Fase 3: servidor MCP (a fazer)

Objetivo: expor as mesmas 3 ferramentas (`consultar_pedido`, `verificar_estoque`,
`listar_pedidos_cliente`) como um servidor **MCP (Model Context Protocol)**, para que
qualquer cliente compatível (Claude Desktop, Claude Code, IDEs) possa usá-las.

Plano:
1. `pip install mcp` (SDK oficial de MCP para Python).
2. Criar `mcp_server/servidor.py` com o `FastMCP`, registrando uma função por ferramenta.
   Reaproveitar `agent.ferramentas.ExecutorFerramentas` para não duplicar a lógica.
3. Rodar via stdio e registrar no Claude Desktop/Claude Code.
4. Gravar um GIF da demo para `docs/` e explicar no README principal a diferença:
   - **Fase 1:** nosso código controla o loop (decide quando chamar o modelo e as ferramentas).
   - **Fase 3:** o cliente MCP controla o loop; nós só fornecemos as ferramentas.
