# Assistente de Pedidos e Estoque com IA (tool calling)

Protótipo de um assistente para uma **distribuidora fictícia** (Distribuidora Horizonte) que
responde perguntas em linguagem natural, como *"o pedido 1033 já saiu?"* ou *"tem fita
adesiva em Curitiba?"*. Um LLM (Claude) decide **qual ferramenta chamar**; o código executa a
chamada na API da empresa e devolve o resultado ao modelo.

O foco do projeto é a **engenharia em volta do LLM**: loop de tool calling feito à mão,
tratamento de erros, medição de **latência e custo por pergunta** e um **benchmark** que
compara modelos.

> Todos os dados (clientes, pedidos, produtos) são fictícios e gerados por `api/seed.py`.

<!-- Coloque aqui um GIF da demo: docs/demo.gif -->

## Arquitetura

```mermaid
sequenceDiagram
    participant U as Usuário
    participant A as Assistente (agent/)
    participant L as Claude (API Anthropic)
    participant D as API da distribuidora (api/)
    U->>A: "Qual o status do pedido 1033?"
    A->>L: pergunta + definição das 3 ferramentas
    L-->>A: tool_use: consultar_pedido(1033)
    A->>D: GET /pedidos/1033
    D-->>A: JSON do pedido
    A->>L: tool_result (JSON)
    L-->>A: resposta final em texto
    A-->>U: resposta + métricas (latência, tokens, custo)
```

| Pasta | O que tem |
|---|---|
| `api/` | API REST (FastAPI + SQLite) que simula o sistema da empresa |
| `agent/` | Definição das ferramentas, loop de tool calling, métricas e CLI |
| `bench/` | 25 perguntas de teste + script de benchmark por modelo |
| `tests/` | Testes da API, das ferramentas e do loop (com cliente falso, sem custo) |
| `mcp_server/` | Fase 3: as mesmas ferramentas como servidor MCP *(a fazer)* |
| `go/` | Fase 4: API reescrita em Go *(a fazer)* |

### Ferramentas

| Ferramenta | Quando o modelo deve usar | Endpoint |
|---|---|---|
| `consultar_pedido(numero_pedido)` | o usuário informou o número | `GET /pedidos/{numero}` |
| `verificar_estoque(produto)` | perguntas sobre disponibilidade | `GET /estoque?busca=` |
| `listar_pedidos_cliente(cliente)` | o usuário só sabe o nome do cliente | `GET /pedidos?cliente=` |

## Como rodar

```powershell
python -m venv .venv
.\.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env      # e coloque sua ANTHROPIC_API_KEY
```

Terminal 1, API da distribuidora (o banco é criado na primeira execução):

```powershell
uvicorn api.main:app --reload
```

Terminal 2, conversa com o assistente:

```powershell
python -m agent --debug
python -m agent "Qual o código de rastreio do pedido 1033?"
python -m agent --modelo claude-haiku-5-5 "Tem papel A4 em estoque?"
```

Exemplo de saída:

```
Assistente: O pedido 1033 (Cafeteria Grão Nobre) está em transporte ... rastreio BR930353157.
[2.41s total | LLM 2.38s em 2 chamada(s) | ferramentas 0.012s: consultar_pedido | tokens ... | US$ ... | claude-opus-5-5]
```

Testes (não chamam a API paga):

```powershell
pytest
```

## Benchmark: acerto, latência e custo por modelo

```powershell
python -m bench.rodar_benchmark                     # 25 perguntas x 3 modelos
python -m bench.rodar_benchmark --limite 5          # teste rápido
python -m bench.rodar_benchmark --modelos claude-sonnet-5-5 --esforco medium
```

O benchmark mede, para cada pergunta, se o modelo chamou **exatamente as ferramentas
esperadas** (incluindo *não* chamar nenhuma em perguntas fora do escopo), a latência total
(separando o tempo do LLM e o das ferramentas), os tokens e o custo. Os resultados ficam
em `bench/resultados/`.

### Resultados

> *Rode o benchmark e cole aqui a tabela gerada em `bench/resultados/resumo-*.md`.*

| Modelo | Esforço | Acerto de ferramenta | Latência p50 | Latência p95 | Tokens médios (in/out) | Custo médio/pergunta | Custo total |
|---|---|---|---|---|---|---|---|
| claude-haiku-5-5 | low | | | | | | |
| claude-sonnet-5-5 | low | | | | | | |
| claude-opus-5-5 | low | | | | | | |

**Conclusão:** *(escreva aqui qual modelo você escolheria e por quê, com base nos números)*

## Decisões técnicas

- **Loop de tool calling escrito à mão.** O SDK da Anthropic tem um *tool runner* que faz o
  loop sozinho, mas aqui o loop manual é intencional: ele deixa explícito o protocolo
  (`tool_use` → executar → `tool_result`) e permite cronometrar cada chamada ao modelo e
  cada ferramenta separadamente.
- **O modelo nunca acessa o banco.** As ferramentas chamam a API REST, como aconteceria com
  um ERP real. O modelo só *pede* uma chamada; o código valida e executa.
- **`strict: true` nas ferramentas.** Garante que os parâmetros gerados pelo modelo sigam o
  JSON Schema (tipos corretos, sem campos extras).
- **Erros viram `tool_result` com `is_error: true`.** Pedido inexistente, API fora do ar ou
  entrada inválida são devolvidos ao modelo, que explica o problema ao usuário em vez de
  quebrar o programa.
- **Todas as ferramentas de uma resposta voltam numa única mensagem.** O modelo pode pedir
  várias ferramentas de uma vez (ex.: comparar dois pedidos); os resultados voltam juntos.
- **Limite de iterações (6).** Evita loops infinitos e custos inesperados.
- **Esforço `low` por padrão.** Perguntas de consulta são simples; menos raciocínio
  significa menos tokens de saída e menor latência. O benchmark permite comparar níveis.
- **Fallback automático no servidor (Opus/Sonnet).** Se o modelo principal recusar uma
  requisição, a própria API refaz a chamada em um modelo alternativo. O custo é calculado
  com o modelo que **de fato** respondeu (`response.model`).
- **Cache de prompt ligado.** O prefixo (ferramentas + system) se repete em toda chamada.
  *Observação:* o cache só é ativado acima de um tamanho mínimo de prompt; com um prompt
  pequeno como este, `cache_read_tokens` pode ficar em zero, e isso aparece nas métricas.
- **Dados determinísticos.** O gerador usa semente fixa, então o benchmark é reprodutível.
- **Custo calculado localmente.** `agent/precos.py` converte `usage` em dólares. Os tokens de
  raciocínio já estão incluídos em `output_tokens`.

## Limitações e próximos passos

- [ ] Fase 3: servidor MCP (`mcp_server/`)
- [ ] Fase 4: API em Go (`go/`)
- [ ] Repetir o benchmark algumas vezes (`--repeticoes 3`) para ter p95 mais confiável
- [ ] Avaliar a **qualidade da resposta** (não só a escolha da ferramenta), por exemplo com
      checagem automática de que números citados existem no `tool_result`
- [ ] Interface web simples (ex.: Streamlit) para a demo
- [ ] Autenticação/escopo por cliente: hoje qualquer usuário consulta qualquer pedido

## Stack

Python 3.13 · Anthropic SDK · FastAPI · SQLite · httpx · pytest
