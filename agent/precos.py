"""Tabela de preços (USD por 1 milhão de tokens) para calcular o custo por chamada.

Fonte: tabela pública de preços da Anthropic (consultada em 2026-12).
Confira https://www.anthropic.com/pricing antes de publicar números: preços mudam.

- cache_write: escrita no cache de prompt (~1,25x o preço de entrada, TTL de 5 min)
- cache_read: leitura do cache de prompt
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Preco:
    entrada: float
    saida: float
    cache_read: float
    cache_write: float


PRECOS: dict[str, Preco] = {
    "claude-opus-5-5": Preco(4.00, 20.00, 0.20, 5.00),
    "claude-sonnet-5-5": Preco(2.00, 10.00, 0.10, 2.50),
    "claude-haiku-5-5": Preco(0.10, 0.50, 0.01, 0.125),
    # modelos que podem responder via fallback automático
    "claude-opus-5": Preco(5.00, 25.00, 0.50, 6.25),
    "claude-sonnet-5": Preco(2.00, 10.00, 0.20, 2.50),
    "claude-opus-4-8": Preco(5.00, 25.00, 0.50, 6.25),
}


def custo_usd(
    modelo: str,
    input_tokens: int,
    output_tokens: int,
    cache_read_tokens: int = 0,
    cache_write_tokens: int = 0,
) -> float | None:
    """Custo em dólares de uma chamada. None se o modelo não estiver na tabela.

    Observação: output_tokens já inclui os tokens de raciocínio (thinking).
    Modelos locais (ollama/...) não têm custo por token.
    """
    if modelo.startswith("ollama/"):
        return 0.0
    preco = PRECOS.get(modelo)
    if preco is None:
        return None
    return (
        input_tokens * preco.entrada
        + output_tokens * preco.saida
        + cache_read_tokens * preco.cache_read
        + cache_write_tokens * preco.cache_write
    ) / 1_000_000
