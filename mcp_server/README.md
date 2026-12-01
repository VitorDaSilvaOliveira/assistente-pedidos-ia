# Servidor MCP da Distribuidora Horizonte

Expõe as 8 ferramentas do assistente (consulta de pedido, estoque e pedidos por cliente,
busca de pedidos com filtros, pedidos atrasados, estoque baixo, ranking de vendas e resumo
por status) pelo **Model Context Protocol**, para que qualquer cliente MCP (Claude Desktop,
Claude Code, IDEs) possa usá-las. A lista completa está no [README principal](../README.md#ferramentas).

## Agente (`agent/`) vs. servidor MCP: qual a diferença?

| | `agent/` (fase 1) | `mcp_server/` (fase 3) |
|---|---|---|
| Quem controla o loop | **nosso código** (chama o modelo, executa ferramentas) | **o cliente MCP** (ex.: Claude Desktop) |
| Quem escolhe o modelo | nós (`--modelo`) | o usuário, no cliente |
| Quem paga o LLM | nós (API) ou ninguém (Ollama) | o plano do usuário no cliente |
| O que nós fornecemos | o assistente inteiro | só as ferramentas |

O servidor é um **adaptador fino** na frente da API REST: não acessa o banco, só chama a
mesma API que o agente usa (Python na porta 8000 ou Go na 8001, via `API_URL`).
Falhas previstas (pedido inexistente, API fora do ar) viram `ToolError`, que chega ao
cliente como `isError: true` com a mensagem.

## Como rodar

1. Suba a API (em um terminal separado):

   ```powershell
   .\.venv\Scripts\python.exe -m uvicorn api.main:app
   ```

2. Conecte o servidor a um cliente MCP.

   **Claude Code (automático):** o projeto já traz um [`.mcp.json`](../.mcp.json) na raiz.
   Basta abrir o Claude Code na pasta do projeto (com o `.venv` criado) e aprovar o servidor
   `distribuidora` quando ele perguntar. No Linux/macOS, troque no arquivo
   `.venv\\Scripts\\python.exe` por `.venv/bin/python` e `mcp_server\\servidor.py` por
   `mcp_server/servidor.py`.

   Nas opções manuais abaixo, troque `CAMINHO` pelo caminho completo da pasta do projeto.

   **Claude Code (manual):**

   ```powershell
   claude mcp add distribuidora -- "CAMINHO\.venv\Scripts\python.exe" "CAMINHO\mcp_server\servidor.py"
   ```

   **Claude Desktop:** em *Settings → Developer → Edit Config*, adicione ao `claude_desktop_config.json`:

   ```json
   {
     "mcpServers": {
       "distribuidora": {
         "command": "CAMINHO\\.venv\\Scripts\\python.exe",
         "args": ["CAMINHO\\mcp_server\\servidor.py"]
       }
     }
   }
   ```

   Reinicie o Claude Desktop e pergunte, por exemplo: *"Qual o código de rastreio do pedido 1033?"*

3. Para depurar sem cliente nenhum, use o MCP Inspector oficial:

   ```powershell
   npx @modelcontextprotocol/inspector "CAMINHO\.venv\Scripts\python.exe" "CAMINHO\mcp_server\servidor.py"
   ```

## Testes

`tests/test_mcp.py` conecta um cliente MCP real ao servidor (em memória) e verifica a lista de
ferramentas, os schemas, as chamadas e o tratamento de erro.
