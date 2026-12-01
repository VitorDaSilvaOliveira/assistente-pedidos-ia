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
	"math"
	"net/http"
	"net/url"
	"os"
	"slices"
	"strconv"
	"strings"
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
	// Rotas literais ("/pedidos/busca") têm prioridade sobre o curinga "/pedidos/{numero}",
	// independentemente da ordem em que são registradas.
	mux.HandleFunc("GET /pedidos/busca", a.buscarPedidos)
	mux.HandleFunc("GET /pedidos/atrasados", a.pedidosAtrasados)
	mux.HandleFunc("GET /pedidos/{numero}", a.consultarPedido)
	mux.HandleFunc("GET /pedidos", a.listarPedidosCliente)
	mux.HandleFunc("GET /estoque", a.verificarEstoque)
	mux.HandleFunc("GET /estoque/baixo", a.estoqueBaixo)
	mux.HandleFunc("GET /relatorios/ranking", a.rankingVendas)
	mux.HandleFunc("GET /relatorios/status", a.resumoPorStatus)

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

func (a *app) buscarPedidos(w http.ResponseWriter, r *http.Request) {
	q := r.URL.Query()
	p := &parametros{q: q}
	f := FiltrosBusca{
		Cliente:          p.texto("cliente", 2, 0),
		Status:           p.opcao("status", statusOrdem),
		Produto:          p.texto("produto", 2, 0),
		QuantidadeMinima: p.inteiro("quantidade_minima", 1, math.MaxInt),
		ValorMinimo:      p.decimal("valor_minimo", 0),
		UF:               p.texto("uf", 2, 2),
		DataInicio:       p.data("data_inicio"),
		DataFim:          p.data("data_fim"),
		Limite:           p.inteiroPadrao("limite", 20, 1, 50),
	}
	if p.erro != "" {
		responderErro(w, http.StatusUnprocessableEntity, p.erro)
		return
	}
	resultado, err := buscarPedidos(a.db, f)
	responder(w, resultado, err)
}

func (a *app) pedidosAtrasados(w http.ResponseWriter, r *http.Request) {
	p := &parametros{q: r.URL.Query()}
	data := p.data("data_referencia")
	if p.erro != "" {
		responderErro(w, http.StatusUnprocessableEntity, p.erro)
		return
	}
	referencia := time.Now()
	if data != nil {
		referencia, _ = time.Parse(time.DateOnly, *data) // já validada em p.data
	}
	// Só a data importa: zera a hora para o cálculo de dias de atraso.
	referencia, _ = time.Parse(time.DateOnly, referencia.Format(time.DateOnly))
	resultado, err := pedidosAtrasados(a.db, referencia)
	responder(w, resultado, err)
}

func (a *app) estoqueBaixo(w http.ResponseWriter, r *http.Request) {
	p := &parametros{q: r.URL.Query()}
	minimo := p.inteiroPadrao("minimo", 50, 0, math.MaxInt)
	deposito := p.texto("deposito", 2, 0)
	if p.erro != "" {
		responderErro(w, http.StatusUnprocessableEntity, p.erro)
		return
	}
	resultado, err := estoqueBaixo(a.db, minimo, deposito)
	responder(w, resultado, err)
}

func (a *app) rankingVendas(w http.ResponseWriter, r *http.Request) {
	p := &parametros{q: r.URL.Query()}
	agruparPor := p.opcao("agrupar_por", []string{"cliente", "produto"})
	inicio, fim := p.data("data_inicio"), p.data("data_fim")
	limite := p.inteiroPadrao("limite", 10, 1, 50)
	if p.erro == "" && agruparPor == nil {
		p.erro = "agrupar_por: obrigatório"
	}
	if p.erro != "" {
		responderErro(w, http.StatusUnprocessableEntity, p.erro)
		return
	}
	resultado, err := rankingVendas(a.db, *agruparPor, inicio, fim, limite)
	responder(w, resultado, err)
}

func (a *app) resumoPorStatus(w http.ResponseWriter, r *http.Request) {
	p := &parametros{q: r.URL.Query()}
	inicio, fim := p.data("data_inicio"), p.data("data_fim")
	if p.erro != "" {
		responderErro(w, http.StatusUnprocessableEntity, p.erro)
		return
	}
	resultado, err := resumoPorStatus(a.db, inicio, fim)
	responder(w, resultado, err)
}

// ---------------------------------------------------------------------------
// Leitura e validação de parâmetros opcionais da query string.
// Cada método devolve nil quando o parâmetro não veio, e guarda o PRIMEIRO
// erro encontrado em p.erro (o handler responde 422 com ele, como o FastAPI).
// ---------------------------------------------------------------------------

type parametros struct {
	q    url.Values
	erro string
}

func (p *parametros) falhar(nome, mensagem string) {
	if p.erro == "" {
		p.erro = nome + ": " + mensagem
	}
}

// texto valida o tamanho em caracteres; maximo 0 = sem limite.
func (p *parametros) texto(nome string, minimo, maximo int) *string {
	if !p.q.Has(nome) {
		return nil
	}
	v := p.q.Get(nome)
	n := len([]rune(v))
	if n < minimo || (maximo > 0 && n > maximo) {
		p.falhar(nome, "tamanho inválido")
		return nil
	}
	return &v
}

func (p *parametros) opcao(nome string, validas []string) *string {
	if !p.q.Has(nome) {
		return nil
	}
	v := p.q.Get(nome)
	if !slices.Contains(validas, v) {
		p.falhar(nome, "use um destes valores: "+strings.Join(validas, ", "))
		return nil
	}
	return &v
}

func (p *parametros) inteiro(nome string, minimo, maximo int) *int {
	if !p.q.Has(nome) {
		return nil
	}
	n, err := strconv.Atoi(p.q.Get(nome))
	if err != nil || n < minimo || n > maximo {
		p.falhar(nome, fmt.Sprintf("informe um inteiro entre %d e %d", minimo, maximo))
		return nil
	}
	return &n
}

func (p *parametros) inteiroPadrao(nome string, padrao, minimo, maximo int) int {
	if n := p.inteiro(nome, minimo, maximo); n != nil {
		return *n
	}
	return padrao
}

func (p *parametros) decimal(nome string, minimo float64) *float64 {
	if !p.q.Has(nome) {
		return nil
	}
	v, err := strconv.ParseFloat(p.q.Get(nome), 64)
	if err != nil || math.IsNaN(v) || math.IsInf(v, 0) || v < minimo {
		p.falhar(nome, "número inválido")
		return nil
	}
	return &v
}

func (p *parametros) data(nome string) *string {
	if !p.q.Has(nome) {
		return nil
	}
	t, err := time.Parse(time.DateOnly, p.q.Get(nome))
	if err != nil {
		p.falhar(nome, "use o formato aaaa-mm-dd")
		return nil
	}
	v := t.Format(time.DateOnly)
	return &v
}

// responder escreve 200 com o JSON do resultado, ou 500 se a consulta falhou.
func responder(w http.ResponseWriter, resultado any, err error) {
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
