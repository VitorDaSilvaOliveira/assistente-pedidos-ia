# API da distribuidora em Go

Reescrita da API REST (`api/`, Python/FastAPI) em Go, com **o mesmo contrato HTTP**. O
assistente e o servidor MCP funcionam com qualquer uma das duas: basta apontar `API_URL`.

Só biblioteca padrão (`net/http`, `database/sql`, `encoding/json`) e o driver
`modernc.org/sqlite`, escrito em Go puro (não precisa de compilador C no Windows).

| Arquivo | O que tem |
|---|---|
| `main.go` | Rotas (`GET /pedidos/{numero}` etc.), handlers, validação de parâmetros, respostas JSON e middleware de log |
| `db.go` | Structs com tags JSON, consultas SQL e a busca tolerante (sem acento e plural) |
| `buscas.go` | Busca de pedidos com filtros, pedidos atrasados, estoque baixo, ranking e resumo por status |

## Rodar

O banco é o mesmo arquivo gerado pela versão Python (`dados/distribuidora.db`). Se ainda
não existir, rode na raiz do projeto: `python -m api.seed`.

```powershell
cd go
go run . -porta 8001
```

Para gerar o executável: `go build -o api-go.exe .`

## Como garantimos que é igual à versão Python

`tests/test_contrato_go.py` compara **97 rotas** nas duas APIs, status e JSON (todos os 60
pedidos, buscas de estoque e de clientes, buscas com filtros, atrasados, estoque baixo,
relatórios e o erro 404), e confere que **15 parâmetros inválidos** dão 422 nas duas.
O CI roda esse teste a cada push:

```powershell
$env:GO_API_URL="http://localhost:8001"; pytest tests/test_contrato_go.py -v
```

## Desempenho: Python vs. Go

Medido com `python -m bench.carga_api` (2.000 requisições, 10 simultâneas, mesma máquina,
notebook com Intel Iris Xe e 40 GB de RAM):

| API | Requisições/s | Latência p50 | Latência p95 | Memória (processo) |
|---|---|---|---|---|
| Python (FastAPI + uvicorn, 1 worker) | 295 | 25,6 ms | 43,7 ms | 53,6 MB |
| Go (net/http) | 657 | 13,2 ms | 32,9 ms | 18,7 MB |

Leitura honesta dos números:
- O gerador de carga é um script Python na mesma máquina, então ele também consome CPU e
  limita o teto medido. Os números servem para comparar as duas APIs, não como valor absoluto.
- O Python rodou com um único worker do uvicorn. Com mais workers a vazão sobe, mas a
  memória também (um processo por worker).
- Para este assistente, a API não é o gargalo: a chamada ao LLM leva segundos, e a API,
  milissegundos. O ganho do Go aparece em custo de infraestrutura (memória e CPU), não na
  experiência do usuário.

## Para estudar

Leia `main.go` e `db.go` junto com o [Tour of Go](https://go.dev/tour). Os comentários
apontam os conceitos usados: structs, ponteiros, slices, `defer`, `range` sobre strings e
tratamento de erro.
