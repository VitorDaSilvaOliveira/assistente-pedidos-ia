from __future__ import annotations

import pytest

from bench.rodar_benchmark import acertou, percentil, resumir


@pytest.mark.parametrize(
    "chamadas, esperadas, opcionais, ok",
    [
        (["consultar_pedido"], ["consultar_pedido"], [], True),
        (["consultar_pedido", "consultar_pedido"], ["consultar_pedido"], [], True),  # repetir pode
        ([], [], [], True),  # fora do escopo: não chamar nada é o certo
        (["verificar_estoque"], [], [], False),  # chamou ferramenta sem precisar
        (["listar_pedidos_cliente"], ["listar_pedidos_cliente", "consultar_pedido"], [], False),
        (["listar_pedidos_cliente", "consultar_pedido"], ["listar_pedidos_cliente"], ["consultar_pedido"], True),
        (["listar_pedidos_cliente", "verificar_estoque"], ["listar_pedidos_cliente"], ["consultar_pedido"], False),
    ],
)
def test_criterio_de_acerto(chamadas, esperadas, opcionais, ok):
    assert acertou(chamadas, esperadas, opcionais) is ok


def test_percentil_nearest_rank():
    valores = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10]
    assert percentil(valores, 50) == 5
    assert percentil(valores, 95) == 10
    assert percentil([7.0], 95) == 7.0


def test_resumo_conta_erro_de_api_como_falha():
    linhas = [
        {"modelo": "m", "esforco": "low", "acertou": True, "latencia_total_s": 1.0,
         "custo_usd": 0.001, "input_tokens": 100, "output_tokens": 10},
        {"modelo": "m", "esforco": "low", "acertou": False, "situacao": "erro_api: timed out"},
    ]
    tabela = resumir(linhas)
    assert "50% (1/2)" in tabela
