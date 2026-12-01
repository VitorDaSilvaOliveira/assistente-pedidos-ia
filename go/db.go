package main

import (
	"database/sql"
	"errors"
	"math"
	"strings"
)

// ---------------------------------------------------------------------------
// Tipos de resposta. As tags `json:"..."` definem o nome de cada campo no JSON,
// iguais aos da versão em Python. Campos *string viram null quando são nil.
// ---------------------------------------------------------------------------

type ItemPedido struct {
	SKU           string  `json:"sku"`
	Produto       string  `json:"produto"`
	Quantidade    int     `json:"quantidade"`
	PrecoUnitario float64 `json:"preco_unitario"`
}

type Pedido struct {
	Numero          int          `json:"numero"`
	DataPedido      string       `json:"data_pedido"`
	Status          string       `json:"status"`
	PrevisaoEntrega *string      `json:"previsao_entrega"`
	Transportadora  *string      `json:"transportadora"`
	CodigoRastreio  *string      `json:"codigo_rastreio"`
	Cliente         string       `json:"cliente"`
	Cidade          string       `json:"cidade"`
	UF              string       `json:"uf"`
	Itens           []ItemPedido `json:"itens"`
	ValorTotal      float64      `json:"valor_total"`
}

type Deposito struct {
	Deposito   string `json:"deposito"`
	Quantidade int    `json:"quantidade"`
	Reservado  int    `json:"reservado"`
	Disponivel int    `json:"disponivel"`
}

type ProdutoEstoque struct {
	SKU             string     `json:"sku"`
	Nome            string     `json:"nome"`
	Categoria       string     `json:"categoria"`
	Unidade         string     `json:"unidade"`
	Preco           float64    `json:"preco"`
	DisponivelTotal int        `json:"disponivel_total"`
	Depositos       []Deposito `json:"depositos"`
}

type ResumoPedido struct {
	Numero          int     `json:"numero"`
	DataPedido      string  `json:"data_pedido"`
	Status          string  `json:"status"`
	PrevisaoEntrega *string `json:"previsao_entrega"`
}

type PedidosCliente struct {
	Cliente string         `json:"cliente"`
	Cidade  string         `json:"cidade"`
	UF      string         `json:"uf"`
	Pedidos []ResumoPedido `json:"pedidos"`
}

// ---------------------------------------------------------------------------
// Consultas
// ---------------------------------------------------------------------------

// buscarPedido retorna (nil, nil) quando o pedido não existe.
func buscarPedido(db *sql.DB, numero int) (*Pedido, error) {
	var p Pedido
	var previsao, transportadora, rastreio sql.NullString

	err := db.QueryRow(`
		SELECT p.numero, p.data_pedido, p.status, p.previsao_entrega, p.transportadora,
		       p.codigo_rastreio, c.nome, c.cidade, c.uf
		FROM pedidos p JOIN clientes c ON c.id = p.cliente_id
		WHERE p.numero = ?`, numero,
	).Scan(&p.Numero, &p.DataPedido, &p.Status, &previsao, &transportadora,
		&rastreio, &p.Cliente, &p.Cidade, &p.UF)
	if errors.Is(err, sql.ErrNoRows) {
		return nil, nil
	}
	if err != nil {
		return nil, err
	}
	p.PrevisaoEntrega = textoOuNil(previsao)
	p.Transportadora = textoOuNil(transportadora)
	p.CodigoRastreio = textoOuNil(rastreio)

	linhas, err := db.Query(`
		SELECT i.sku, pr.nome, i.quantidade, i.preco_unitario
		FROM itens_pedido i JOIN produtos pr ON pr.sku = i.sku
		WHERE i.numero_pedido = ?`, numero)
	if err != nil {
		return nil, err
	}
	defer linhas.Close()

	p.Itens = []ItemPedido{} // slice vazio vira [] no JSON (nil viraria null)
	total := 0.0
	for linhas.Next() {
		var item ItemPedido
		if err := linhas.Scan(&item.SKU, &item.Produto, &item.Quantidade, &item.PrecoUnitario); err != nil {
			return nil, err
		}
		total += float64(item.Quantidade) * item.PrecoUnitario
		p.Itens = append(p.Itens, item)
	}
	p.ValorTotal = math.Round(total*100) / 100
	return &p, linhas.Err()
}

func buscarEstoque(db *sql.DB, busca string) ([]ProdutoEstoque, error) {
	linhas, err := db.Query(`SELECT sku, nome, categoria, unidade, preco FROM produtos ORDER BY sku`)
	if err != nil {
		return nil, err
	}
	var encontrados []ProdutoEstoque
	for linhas.Next() {
		var p ProdutoEstoque
		if err := linhas.Scan(&p.SKU, &p.Nome, &p.Categoria, &p.Unidade, &p.Preco); err != nil {
			linhas.Close()
			return nil, err
		}
		if bate(busca, p.SKU, p.Nome, p.Categoria) {
			encontrados = append(encontrados, p)
		}
	}
	linhas.Close()

	resultado := []ProdutoEstoque{}
	for _, p := range encontrados {
		deps, err := db.Query(`
			SELECT deposito, quantidade, reservado FROM estoque
			WHERE sku = ? ORDER BY deposito`, p.SKU)
		if err != nil {
			return nil, err
		}
		p.Depositos = []Deposito{}
		for deps.Next() {
			var d Deposito
			if err := deps.Scan(&d.Deposito, &d.Quantidade, &d.Reservado); err != nil {
				deps.Close()
				return nil, err
			}
			d.Disponivel = d.Quantidade - d.Reservado
			p.DisponivelTotal += d.Disponivel
			p.Depositos = append(p.Depositos, d)
		}
		deps.Close()
		resultado = append(resultado, p)
	}
	return resultado, nil
}

func pedidosDoCliente(db *sql.DB, busca string, limite int) ([]PedidosCliente, error) {
	type cliente struct {
		id               int
		nome, cidade, uf string
	}

	linhas, err := db.Query(`SELECT id, nome, cidade, uf FROM clientes ORDER BY id`)
	if err != nil {
		return nil, err
	}
	var encontrados []cliente
	for linhas.Next() {
		var c cliente
		if err := linhas.Scan(&c.id, &c.nome, &c.cidade, &c.uf); err != nil {
			linhas.Close()
			return nil, err
		}
		if bate(busca, c.nome) {
			encontrados = append(encontrados, c)
		}
	}
	linhas.Close()

	resultado := []PedidosCliente{}
	for _, c := range encontrados {
		peds, err := db.Query(`
			SELECT numero, data_pedido, status, previsao_entrega
			FROM pedidos WHERE cliente_id = ?
			ORDER BY data_pedido DESC, numero DESC LIMIT ?`, c.id, limite)
		if err != nil {
			return nil, err
		}
		item := PedidosCliente{Cliente: c.nome, Cidade: c.cidade, UF: c.uf, Pedidos: []ResumoPedido{}}
		for peds.Next() {
			var rp ResumoPedido
			var previsao sql.NullString
			if err := peds.Scan(&rp.Numero, &rp.DataPedido, &rp.Status, &previsao); err != nil {
				peds.Close()
				return nil, err
			}
			rp.PrevisaoEntrega = textoOuNil(previsao)
			item.Pedidos = append(item.Pedidos, rp)
		}
		peds.Close()
		resultado = append(resultado, item)
	}
	return resultado, nil
}

func textoOuNil(v sql.NullString) *string {
	if !v.Valid {
		return nil
	}
	return &v.String
}

// ---------------------------------------------------------------------------
// Busca tolerante: ignora acentos, maiúsculas e plural simples ("caixas").
// Mesma regra de api/db.py.
// ---------------------------------------------------------------------------

var semAcento = strings.NewReplacer(
	"á", "a", "à", "a", "â", "a", "ã", "a", "ä", "a",
	"é", "e", "è", "e", "ê", "e", "ë", "e",
	"í", "i", "ì", "i", "î", "i", "ï", "i",
	"ó", "o", "ò", "o", "ô", "o", "õ", "o", "ö", "o",
	"ú", "u", "ù", "u", "û", "u", "ü", "u",
	"ç", "c", "ñ", "n",
	"Á", "A", "À", "A", "Â", "A", "Ã", "A", "Ä", "A",
	"É", "E", "È", "E", "Ê", "E", "Ë", "E",
	"Í", "I", "Ì", "I", "Î", "I", "Ï", "I",
	"Ó", "O", "Ò", "O", "Ô", "O", "Õ", "O", "Ö", "O",
	"Ú", "U", "Ù", "U", "Û", "U", "Ü", "U",
	"Ç", "C", "Ñ", "N",
)

func normalizar(texto string) string {
	texto = semAcento.Replace(texto)
	var b strings.Builder
	for _, r := range texto { // `range` numa string percorre runas (caracteres Unicode)
		if r < 128 {
			b.WriteRune(r)
		}
	}
	return strings.ToLower(b.String())
}

func bate(busca string, campos ...string) bool {
	alvo := normalizar(strings.Join(campos, " "))
	termos := strings.Fields(normalizar(busca))
	if len(termos) == 0 {
		return false
	}
	for _, t := range termos {
		if !strings.Contains(alvo, t) && !strings.Contains(alvo, strings.TrimRight(t, "s")) {
			return false
		}
	}
	return true
}
