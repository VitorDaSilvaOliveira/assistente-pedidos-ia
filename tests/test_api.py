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
