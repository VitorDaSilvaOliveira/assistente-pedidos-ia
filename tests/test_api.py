from __future__ import annotations


def test_saude(api_client):
    assert api_client.get("/saude").json() == {"status": "ok"}


def test_consultar_pedido_existente(api_client):
    resp = api_client.get("/pedidos/1001")
    assert resp.status_code == 200
    pedido = resp.json()
    assert pedido["numero"] == 1001
    assert pedido["cliente"]
    assert pedido["itens"], "todo pedido tem ao menos um item"
    total = sum(i["quantidade"] * i["preco_unitario"] for i in pedido["itens"])
    assert pedido["valor_total"] == round(total, 2)


def test_pedido_inexistente_retorna_404(api_client):
    assert api_client.get("/pedidos/9999").status_code == 404


def test_dados_sao_deterministicos(api_client, tmp_path, monkeypatch):
    primeiro = api_client.get("/pedidos/1030").json()
    monkeypatch.setenv("DB_PATH", str(tmp_path / "outro.db"))
    segundo = api_client.get("/pedidos/1030").json()
    assert primeiro == segundo


def test_estoque_busca_por_nome(api_client):
    skus = {p["sku"] for p in api_client.get("/estoque", params={"busca": "fita adesiva"}).json()}
    assert skus == {"FT-4850", "FT-4850M"}


def test_estoque_ignora_acento_e_plural(api_client):
    skus = {p["sku"] for p in api_client.get("/estoque", params={"busca": "caixas papelao"}).json()}
    assert skus == {"CX-403020", "CX-604040"}


def test_estoque_disponivel_desconta_reservado(api_client):
    produto = api_client.get("/estoque", params={"busca": "DT-5L"}).json()[0]
    for d in produto["depositos"]:
        assert d["disponivel"] == d["quantidade"] - d["reservado"]
    assert produto["disponivel_total"] == sum(d["disponivel"] for d in produto["depositos"])


def test_estoque_produto_inexistente(api_client):
    assert api_client.get("/estoque", params={"busca": "luva de latex"}).json() == []


def test_pedidos_do_cliente(api_client):
    resultado = api_client.get("/pedidos", params={"cliente": "pao dourado"}).json()
    assert len(resultado) == 1
    assert resultado[0]["cliente"] == "Padaria Pão Dourado"
    datas = [p["data_pedido"] for p in resultado[0]["pedidos"]]
    assert datas == sorted(datas, reverse=True)


# --------------------------------------------------------------------------
# Buscas com filtros e relatórios
# --------------------------------------------------------------------------

def test_busca_sem_filtros_retorna_todos_com_limite(api_client):
    r = api_client.get("/pedidos/busca").json()
    assert r["total_encontrado"] == 60
    assert r["exibindo"] == len(r["pedidos"]) == 20


def test_busca_quantidade_minima_vale_por_item(api_client):
    r = api_client.get("/pedidos/busca", params={"quantidade_minima": 21, "limite": 50}).json()
    assert r["total_encontrado"] == 49
    for p in r["pedidos"]:
        assert any(i["quantidade"] >= 21 for i in p["itens"])


def test_busca_quantidade_minima_com_produto_considera_so_o_produto(api_client):
    r = api_client.get("/pedidos/busca", params={"produto": "fita", "quantidade_minima": 40}).json()
    assert r["total_encontrado"] > 0
    for p in r["pedidos"]:
        fitas = [i for i in p["itens"] if i["sku"].startswith("FT-")]
        assert any(i["quantidade"] >= 40 for i in fitas)


def test_busca_combina_filtros(api_client):
    r = api_client.get("/pedidos/busca", params={"status": "em_transporte", "uf": "sp"}).json()
    assert r["total_encontrado"] > 0
    assert all(p["status"] == "em_transporte" and p["uf"] == "SP" for p in r["pedidos"])


def test_busca_por_periodo_e_valor(api_client):
    params = {"data_inicio": "2026-11-10", "data_fim": "2026-11-20", "valor_minimo": 1000}
    r = api_client.get("/pedidos/busca", params=params).json()
    for p in r["pedidos"]:
        assert "2026-11-10" <= p["data_pedido"] <= "2026-11-20"
        assert p["valor_total"] >= 1000


def test_busca_valida_parametros(api_client):
    assert api_client.get("/pedidos/busca", params={"status": "atrasado"}).status_code == 422
    assert api_client.get("/pedidos/busca", params={"data_inicio": "ontem"}).status_code == 422


def test_pedidos_atrasados(api_client):
    r = api_client.get("/pedidos/atrasados", params={"data_referencia": "2026-12-01"}).json()
    assert r["data_referencia"] == "2026-12-01"
    assert r["total"] == len(r["pedidos"]) > 0
    dias = [p["dias_atraso"] for p in r["pedidos"]]
    assert dias == sorted(dias, reverse=True)
    for p in r["pedidos"]:
        assert p["status"] not in ("entregue", "cancelado")
        assert p["previsao_entrega"] < "2026-12-01"


def test_nada_atrasado_antes_dos_pedidos_existirem(api_client):
    r = api_client.get("/pedidos/atrasados", params={"data_referencia": "2026-10-01"}).json()
    assert r["total"] == 0


def test_estoque_baixo(api_client):
    itens = api_client.get("/estoque/baixo", params={"minimo": 30}).json()
    assert itens
    assert all(i["disponivel"] < 30 for i in itens)
    disponiveis = [i["disponivel"] for i in itens]
    assert disponiveis == sorted(disponiveis)


def test_estoque_baixo_por_deposito(api_client):
    itens = api_client.get("/estoque/baixo", params={"minimo": 200, "deposito": "curitiba"}).json()
    assert itens
    assert {i["deposito"] for i in itens} == {"Curitiba/PR"}


def test_ranking_clientes_ignora_cancelados(api_client):
    ranking = api_client.get("/relatorios/ranking", params={"agrupar_por": "cliente", "limite": 50}).json()
    total_ranking = sum(r["valor_total"] for r in ranking["ranking"])
    resumo = api_client.get("/relatorios/status").json()
    total_sem_cancelados = sum(s["valor_total"] for s in resumo if s["status"] != "cancelado")
    assert round(total_ranking, 2) == round(total_sem_cancelados, 2)
    valores = [r["valor_total"] for r in ranking["ranking"]]
    assert valores == sorted(valores, reverse=True)
    assert [r["posicao"] for r in ranking["ranking"]] == list(range(1, len(valores) + 1))


def test_ranking_exige_agrupamento(api_client):
    assert api_client.get("/relatorios/ranking").status_code == 422


def test_resumo_por_status_soma_todos_os_pedidos(api_client):
    resumo = api_client.get("/relatorios/status").json()
    assert [s["status"] for s in resumo][0] == "aguardando_pagamento"
    assert len(resumo) == 6
    assert sum(s["pedidos"] for s in resumo) == 60
