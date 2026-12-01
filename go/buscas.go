package main

// Buscas com filtros e relatórios. Mesma lógica de api/db.py (seção "Buscas com
// filtros e relatórios"): carregar todos os pedidos uma vez e filtrar em memória.
// Com 60 pedidos isso é instantâneo; com milhões, os filtros iriam para o SQL.

import (
	"database/sql"
	"math"
	"sort"
	"strings"
	"time"
)

var statusOrdem = []string{
	"aguardando_pagamento", "em_separacao", "faturado", "em_transporte", "entregue", "cancelado",
}

// ---------------------------------------------------------------------------
// Tipos de resposta
// ---------------------------------------------------------------------------

type ItemResumo struct {
	SKU        string `json:"sku"`
	Produto    string `json:"produto"`
	Quantidade int    `json:"quantidade"`
}

type PedidoEncontrado struct {
	Numero          int          `json:"numero"`
	DataPedido      string       `json:"data_pedido"`
	Status          string       `json:"status"`
	PrevisaoEntrega *string      `json:"previsao_entrega"`
	Cliente         string       `json:"cliente"`
	UF              string       `json:"uf"`
	Itens           []ItemResumo `json:"itens"`
	ValorTotal      float64      `json:"valor_total"`
}

type ResultadoBusca struct {
	TotalEncontrado int                `json:"total_encontrado"`
	Exibindo        int                `json:"exibindo"`
	Pedidos         []PedidoEncontrado `json:"pedidos"`
}

type PedidoAtrasado struct {
	Numero          int    `json:"numero"`
	Cliente         string `json:"cliente"`
	Status          string `json:"status"`
	PrevisaoEntrega string `json:"previsao_entrega"`
	DiasAtraso      int    `json:"dias_atraso"`
}

type ResultadoAtrasados struct {
	DataReferencia string           `json:"data_referencia"`
	Total          int              `json:"total"`
	Pedidos        []PedidoAtrasado `json:"pedidos"`
}

type EstoqueBaixo struct {
	SKU        string `json:"sku"`
	Nome       string `json:"nome"`
	Categoria  string `json:"categoria"`
	Deposito   string `json:"deposito"`
	Quantidade int    `json:"quantidade"`
	Reservado  int    `json:"reservado"`
	Disponivel int    `json:"disponivel"`
}

type PosicaoRanking struct {
	Posicao    int     `json:"posicao"`
	Nome       string  `json:"nome"`
	Pedidos    int     `json:"pedidos"`
	Quantidade int     `json:"quantidade"`
	ValorTotal float64 `json:"valor_total"`
}

type ResultadoRanking struct {
	AgruparPor string           `json:"agrupar_por"`
	DataInicio *string          `json:"data_inicio"`
	DataFim    *string          `json:"data_fim"`
	Ranking    []PosicaoRanking `json:"ranking"`
}

type ResumoStatus struct {
	Status     string  `json:"status"`
	Pedidos    int     `json:"pedidos"`
	ValorTotal float64 `json:"valor_total"`
}

// FiltrosBusca usa ponteiros: nil significa "filtro não informado".
type FiltrosBusca struct {
	Cliente, Status, Produto, UF, DataInicio, DataFim *string
	QuantidadeMinima                                  *int
	ValorMinimo                                       *float64
	Limite                                            int
}

// ---------------------------------------------------------------------------
// Carga de todos os pedidos (mais recentes primeiro), com itens e valor total
// ---------------------------------------------------------------------------

type itemCompleto struct {
	sku, produto  string
	quantidade    int
	precoUnitario float64
}

type pedidoCompleto struct {
	numero             int
	dataPedido, status string
	previsao           *string
	cliente, uf        string
	itens              []itemCompleto
	valorTotal         float64
}

func todosPedidos(db *sql.DB) ([]pedidoCompleto, error) {
	linhas, err := db.Query(`
		SELECT p.numero, p.data_pedido, p.status, p.previsao_entrega, c.nome, c.uf
		FROM pedidos p JOIN clientes c ON c.id = p.cliente_id
		ORDER BY p.data_pedido DESC, p.numero DESC`)
	if err != nil {
		return nil, err
	}
	var pedidos []pedidoCompleto
	for linhas.Next() {
		var p pedidoCompleto
		var previsao sql.NullString
		if err := linhas.Scan(&p.numero, &p.dataPedido, &p.status, &previsao, &p.cliente, &p.uf); err != nil {
			linhas.Close()
			return nil, err
		}
		p.previsao = textoOuNil(previsao)
		pedidos = append(pedidos, p)
	}
	linhas.Close()

	itens, err := db.Query(`
		SELECT i.numero_pedido, i.sku, pr.nome, i.quantidade, i.preco_unitario
		FROM itens_pedido i JOIN produtos pr ON pr.sku = i.sku
		ORDER BY i.rowid`)
	if err != nil {
		return nil, err
	}
	porPedido := map[int][]itemCompleto{}
	for itens.Next() {
		var numero int
		var i itemCompleto
		if err := itens.Scan(&numero, &i.sku, &i.produto, &i.quantidade, &i.precoUnitario); err != nil {
			itens.Close()
			return nil, err
		}
		porPedido[numero] = append(porPedido[numero], i)
	}
	itens.Close()

	for n := range pedidos {
		p := &pedidos[n] // ponteiro: altera o elemento do slice, não uma cópia
		p.itens = porPedido[p.numero]
		total := 0.0
		for _, i := range p.itens {
			total += float64(i.quantidade) * i.precoUnitario
		}
		p.valorTotal = arredondar(total)
	}
	return pedidos, nil
}

func arredondar(valor float64) float64 {
	return math.Round(valor*100) / 100
}

func noPeriodo(data string, inicio, fim *string) bool {
	// Datas ISO (aaaa-mm-dd) podem ser comparadas como texto.
	return (inicio == nil || data >= *inicio) && (fim == nil || data <= *fim)
}

// ---------------------------------------------------------------------------
// Consultas
// ---------------------------------------------------------------------------

func buscarPedidos(db *sql.DB, f FiltrosBusca) (ResultadoBusca, error) {
	pedidos, err := todosPedidos(db)
	if err != nil {
		return ResultadoBusca{}, err
	}

	encontrados := []PedidoEncontrado{}
	for _, p := range pedidos {
		if f.Cliente != nil && !bate(*f.Cliente, p.cliente) {
			continue
		}
		if f.Status != nil && p.status != *f.Status {
			continue
		}
		if f.UF != nil && p.uf != strings.ToUpper(*f.UF) {
			continue
		}
		if !noPeriodo(p.dataPedido, f.DataInicio, f.DataFim) {
			continue
		}

		alvo := p.itens
		if f.Produto != nil {
			alvo = nil
			for _, i := range p.itens {
				if bate(*f.Produto, i.sku, i.produto) {
					alvo = append(alvo, i)
				}
			}
			if len(alvo) == 0 {
				continue
			}
		}
		if f.QuantidadeMinima != nil {
			algum := false
			for _, i := range alvo {
				if i.quantidade >= *f.QuantidadeMinima {
					algum = true
					break
				}
			}
			if !algum {
				continue
			}
		}
		if f.ValorMinimo != nil && p.valorTotal < *f.ValorMinimo {
			continue
		}

		itens := []ItemResumo{}
		for _, i := range p.itens {
			itens = append(itens, ItemResumo{SKU: i.sku, Produto: i.produto, Quantidade: i.quantidade})
		}
		encontrados = append(encontrados, PedidoEncontrado{
			Numero: p.numero, DataPedido: p.dataPedido, Status: p.status,
			PrevisaoEntrega: p.previsao, Cliente: p.cliente, UF: p.uf,
			Itens: itens, ValorTotal: p.valorTotal,
		})
	}

	exibindo := min(f.Limite, len(encontrados))
	return ResultadoBusca{
		TotalEncontrado: len(encontrados),
		Exibindo:        exibindo,
		Pedidos:         encontrados[:exibindo],
	}, nil
}

func pedidosAtrasados(db *sql.DB, referencia time.Time) (ResultadoAtrasados, error) {
	pedidos, err := todosPedidos(db)
	if err != nil {
		return ResultadoAtrasados{}, err
	}
	ref := referencia.Format(time.DateOnly)

	atrasados := []PedidoAtrasado{}
	for _, p := range pedidos {
		if p.status == "entregue" || p.status == "cancelado" || p.previsao == nil || *p.previsao >= ref {
			continue
		}
		previsao, err := time.Parse(time.DateOnly, *p.previsao)
		if err != nil {
			return ResultadoAtrasados{}, err
		}
		atrasados = append(atrasados, PedidoAtrasado{
			Numero: p.numero, Cliente: p.cliente, Status: p.status,
			PrevisaoEntrega: *p.previsao,
			DiasAtraso:      int(referencia.Sub(previsao).Hours() / 24),
		})
	}
	sort.Slice(atrasados, func(a, b int) bool {
		if atrasados[a].DiasAtraso != atrasados[b].DiasAtraso {
			return atrasados[a].DiasAtraso > atrasados[b].DiasAtraso
		}
		return atrasados[a].Numero < atrasados[b].Numero
	})
	return ResultadoAtrasados{DataReferencia: ref, Total: len(atrasados), Pedidos: atrasados}, nil
}

func estoqueBaixo(db *sql.DB, minimo int, deposito *string) ([]EstoqueBaixo, error) {
	linhas, err := db.Query(`
		SELECT p.sku, p.nome, p.categoria, e.deposito, e.quantidade, e.reservado
		FROM estoque e JOIN produtos p ON p.sku = e.sku`)
	if err != nil {
		return nil, err
	}
	defer linhas.Close()

	resultado := []EstoqueBaixo{}
	for linhas.Next() {
		var e EstoqueBaixo
		if err := linhas.Scan(&e.SKU, &e.Nome, &e.Categoria, &e.Deposito, &e.Quantidade, &e.Reservado); err != nil {
			return nil, err
		}
		e.Disponivel = e.Quantidade - e.Reservado
		if e.Disponivel >= minimo || (deposito != nil && !bate(*deposito, e.Deposito)) {
			continue
		}
		resultado = append(resultado, e)
	}
	sort.Slice(resultado, func(a, b int) bool {
		x, y := resultado[a], resultado[b]
		if x.Disponivel != y.Disponivel {
			return x.Disponivel < y.Disponivel
		}
		if x.SKU != y.SKU {
			return x.SKU < y.SKU
		}
		return x.Deposito < y.Deposito
	})
	return resultado, linhas.Err()
}

func rankingVendas(db *sql.DB, agruparPor string, inicio, fim *string, limite int) (ResultadoRanking, error) {
	pedidos, err := todosPedidos(db)
	if err != nil {
		return ResultadoRanking{}, err
	}

	type grupo struct {
		pedidos    map[int]bool // map usado como conjunto
		quantidade int
		valor      float64
	}
	grupos := map[string]*grupo{}
	somar := func(nome string, numero int, itens []itemCompleto) {
		g, existe := grupos[nome]
		if !existe {
			g = &grupo{pedidos: map[int]bool{}}
			grupos[nome] = g
		}
		g.pedidos[numero] = true
		for _, i := range itens {
			g.quantidade += i.quantidade
			g.valor += float64(i.quantidade) * i.precoUnitario
		}
	}

	for _, p := range pedidos {
		if p.status == "cancelado" || !noPeriodo(p.dataPedido, inicio, fim) {
			continue
		}
		if agruparPor == "cliente" {
			somar(p.cliente, p.numero, p.itens)
		} else {
			for _, i := range p.itens {
				somar(i.produto, p.numero, []itemCompleto{i})
			}
		}
	}

	ranking := []PosicaoRanking{}
	for nome, g := range grupos {
		ranking = append(ranking, PosicaoRanking{
			Nome: nome, Pedidos: len(g.pedidos), Quantidade: g.quantidade, ValorTotal: arredondar(g.valor),
		})
	}
	sort.Slice(ranking, func(a, b int) bool {
		if ranking[a].ValorTotal != ranking[b].ValorTotal {
			return ranking[a].ValorTotal > ranking[b].ValorTotal
		}
		return ranking[a].Nome < ranking[b].Nome
	})
	ranking = ranking[:min(limite, len(ranking))]
	for n := range ranking {
		ranking[n].Posicao = n + 1
	}
	return ResultadoRanking{AgruparPor: agruparPor, DataInicio: inicio, DataFim: fim, Ranking: ranking}, nil
}

func resumoPorStatus(db *sql.DB, inicio, fim *string) ([]ResumoStatus, error) {
	pedidos, err := todosPedidos(db)
	if err != nil {
		return nil, err
	}
	contagem := map[string]int{}
	valores := map[string]float64{}
	for _, p := range pedidos {
		if noPeriodo(p.dataPedido, inicio, fim) {
			contagem[p.status]++
			valores[p.status] += p.valorTotal
		}
	}
	resumo := []ResumoStatus{}
	for _, s := range statusOrdem {
		resumo = append(resumo, ResumoStatus{Status: s, Pedidos: contagem[s], ValorTotal: arredondar(valores[s])})
	}
	return resumo, nil
}
