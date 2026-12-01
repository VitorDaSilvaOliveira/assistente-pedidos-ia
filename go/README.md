# Fase 4: reescrita parcial em Go (a fazer)

Antes: fazer o [Tour of Go](https://go.dev/tour).

Objetivo: reescrever a **API da distribuidora** (`api/`) em Go, mantendo o mesmo contrato
HTTP, para que o assistente em Python funcione sem nenhuma mudança (basta apontar `API_URL`).

Plano:
1. `go mod init` + `net/http` (ou `chi`) + driver SQLite (`modernc.org/sqlite`, sem CGO).
2. Endpoints: `GET /saude`, `GET /pedidos/{numero}`, `GET /pedidos?cliente=`, `GET /estoque?busca=`.
3. Reusar o mesmo arquivo `dados/distribuidora.db` gerado pelo Python.
4. Rodar os testes de contrato (`tests/test_api.py`) contra as duas versões.
5. Comparar no README: latência p50/p95 (ex.: com `hey` ou `wrk`), memória e tamanho do binário.
