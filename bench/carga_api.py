"""Teste de carga simples: compara latência e vazão da API em Python e em Go.

Não usa LLM (custo zero). Faz as mesmas requisições, com N clientes simultâneos,
contra cada URL informada.

Uso:
    python -m bench.carga_api --urls http://127.0.0.1:8000 http://127.0.0.1:8001
    python -m bench.carga_api --urls http://127.0.0.1:8000 --requisicoes 2000 --concorrencia 20
"""

from __future__ import annotations

import argparse
import statistics
import sys
import time
from concurrent.futures import ThreadPoolExecutor

import httpx

from bench.rodar_benchmark import percentil

ROTAS = [
    "/pedidos/1033",
    "/pedidos/1010",
    "/estoque?busca=fita",
    "/estoque?busca=caixas papelao",
    "/pedidos?cliente=lanchonete",
]


def medir(url: str, total: int, concorrencia: int) -> dict:
    with httpx.Client(base_url=url, timeout=10) as http:
        http.get("/saude").raise_for_status()
        for rota in ROTAS:  # aquecimento
            http.get(rota)

        def uma(i: int) -> float:
            t0 = time.perf_counter()
            http.get(ROTAS[i % len(ROTAS)]).raise_for_status()
            return (time.perf_counter() - t0) * 1000

        inicio = time.perf_counter()
        with ThreadPoolExecutor(max_workers=concorrencia) as pool:
            latencias = list(pool.map(uma, range(total)))
        duracao = time.perf_counter() - inicio

    return {
        "url": url,
        "req_s": total / duracao,
        "p50": percentil(latencias, 50),
        "p95": percentil(latencias, 95),
        "media": statistics.mean(latencias),
    }


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--urls", nargs="+", default=["http://127.0.0.1:8000", "http://127.0.0.1:8001"])
    parser.add_argument("--requisicoes", type=int, default=1000)
    parser.add_argument("--concorrencia", type=int, default=10)
    args = parser.parse_args()

    print(f"{args.requisicoes} requisições, {args.concorrencia} simultâneas\n")
    print("| API | Requisições/s | Latência p50 | Latência p95 | Média |")
    print("|---|---|---|---|---|")
    for url in args.urls:
        try:
            r = medir(url, args.requisicoes, args.concorrencia)
        except httpx.HTTPError as exc:
            print(f"| {url} | indisponível ({type(exc).__name__}) | | | |")
            continue
        print(f"| {r['url']} | {r['req_s']:.0f} | {r['p50']:.1f} ms | {r['p95']:.1f} ms | {r['media']:.1f} ms |")


if __name__ == "__main__":
    main()
