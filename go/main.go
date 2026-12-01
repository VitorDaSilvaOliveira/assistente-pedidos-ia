// API da Distribuidora Horizonte reescrita em Go.
//
// Mesmo contrato HTTP da versão em Python (api/main.py): o assistente e o servidor
// MCP funcionam com qualquer uma das duas, bastando trocar API_URL.
//
// Rodar (de dentro da pasta go/):
//
//	go run . -porta 8001
//
// Conceitos de Go usados aqui (veja o Tour of Go): pacotes e imports, structs com
// tags JSON, ponteiros (*string para valores que podem ser null), slices, maps,
// tratamento de erro com `if err != nil`, funções como valores (handlers HTTP)
// e o roteador da biblioteca padrão (net/http, Go 1.22+).
package main

import (
	"database/sql"
	"encoding/json"
	"flag"
	"fmt"
	"log"
	"net/http"
	"os"
	"strconv"
	"time"

	_ "modernc.org/sqlite" // driver SQLite em Go puro (não precisa de compilador C)
)

// app guarda as dependências dos handlers (aqui, só a conexão com o banco).
type app struct {
	db *sql.DB
}

func main() {
	caminhoPadrao := os.Getenv("DB_PATH")
	if caminhoPadrao == "" {
		caminhoPadrao = "../dados/distribuidora.db"
	}
	porta := flag.Int("porta", 8001, "porta HTTP")
	caminhoDB := flag.String("db", caminhoPadrao, "arquivo SQLite gerado pela versão Python")
	flag.Parse()

	if _, err := os.Stat(*caminhoDB); err != nil {
		log.Fatalf("banco não encontrado em %s: gere com `python -m api.seed` na raiz do projeto", *caminhoDB)
	}

	db, err := sql.Open("sqlite", *caminhoDB)
	if err != nil {
		log.Fatal(err)
	}
	defer db.Close() // `defer` roda quando a função main terminar

	a := &app{db: db}

	mux := http.NewServeMux()
	mux.HandleFunc("GET /saude", a.saude)
	mux.HandleFunc("GET /pedidos/{numero}", a.consultarPedido)
	mux.HandleFunc("GET /pedidos", a.listarPedidosCliente)
	mux.HandleFunc("GET /estoque", a.verificarEstoque)

	endereco := fmt.Sprintf(":%d", *porta)
	log.Printf("API Go ouvindo em http://localhost%s (banco: %s)", endereco, *caminhoDB)
	log.Fatal(http.ListenAndServe(endereco, registrarAcesso(mux)))
}

// ---------------------------------------------------------------------------
// Handlers
// ---------------------------------------------------------------------------

func (a *app) saude(w http.ResponseWriter, r *http.Request) {
	responderJSON(w, http.StatusOK, map[string]string{"status": "ok"})
}

func (a *app) consultarPedido(w http.ResponseWriter, r *http.Request) {
	numero, err := strconv.Atoi(r.PathValue("numero"))
	if err != nil {
		responderErro(w, http.StatusUnprocessableEntity, "numero deve ser um inteiro")
		return
	}

	pedido, err := buscarPedido(a.db, numero)
	if err != nil {
		responderErro(w, http.StatusInternalServerError, err.Error())
		return
	}
	if pedido == nil {
		responderErro(w, http.StatusNotFound, fmt.Sprintf("Pedido %d não encontrado", numero))
		return
	}
	responderJSON(w, http.StatusOK, pedido)
}

func (a *app) listarPedidosCliente(w http.ResponseWriter, r *http.Request) {
	cliente := r.URL.Query().Get("cliente")
	if len([]rune(cliente)) < 2 {
		responderErro(w, http.StatusUnprocessableEntity, "cliente: informe ao menos 2 caracteres")
		return
	}

	limite := 10
	if valor := r.URL.Query().Get("limite"); valor != "" {
		n, err := strconv.Atoi(valor)
		if err != nil || n < 1 || n > 50 {
			responderErro(w, http.StatusUnprocessableEntity, "limite deve estar entre 1 e 50")
			return
		}
		limite = n
	}

	resultado, err := pedidosDoCliente(a.db, cliente, limite)
	if err != nil {
		responderErro(w, http.StatusInternalServerError, err.Error())
		return
	}
	responderJSON(w, http.StatusOK, resultado)
}

func (a *app) verificarEstoque(w http.ResponseWriter, r *http.Request) {
	busca := r.URL.Query().Get("busca")
	if len([]rune(busca)) < 2 {
		responderErro(w, http.StatusUnprocessableEntity, "busca: informe ao menos 2 caracteres")
		return
	}

	resultado, err := buscarEstoque(a.db, busca)
	if err != nil {
		responderErro(w, http.StatusInternalServerError, err.Error())
		return
	}
	responderJSON(w, http.StatusOK, resultado)
}

// ---------------------------------------------------------------------------
// Utilitários HTTP
// ---------------------------------------------------------------------------

func responderJSON(w http.ResponseWriter, status int, corpo any) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(status)
	enc := json.NewEncoder(w)
	enc.SetEscapeHTML(false)
	if err := enc.Encode(corpo); err != nil {
		log.Printf("erro ao escrever JSON: %v", err)
	}
}

// Mesmo formato de erro do FastAPI: {"detail": "..."}
func responderErro(w http.ResponseWriter, status int, mensagem string) {
	responderJSON(w, status, map[string]string{"detail": mensagem})
}

// registrarAcesso é um "middleware": embrulha o handler e loga cada requisição.
func registrarAcesso(proximo http.Handler) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		inicio := time.Now()
		proximo.ServeHTTP(w, r)
		log.Printf("%s %s (%s)", r.Method, r.URL.RequestURI(), time.Since(inicio))
	})
}
