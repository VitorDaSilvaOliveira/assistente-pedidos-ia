"""Benchmark: acerto na escolha de ferramentas, latência e custo por modelo.

ATENÇÃO: cada execução faz chamadas reais (e pagas) à API da Anthropic.
Com as 25 perguntas e os 3 modelos, o custo costuma ficar em centavos de dólar,
mas confira o resumo impresso ao final.

Pré-requisito: a API da distribuidora rodando (uvicorn api.main:app).

Uso:
    python -m bench.rodar_benchmark
    python -m bench.rodar_benchmark --modelos claude-haiku-5-5 claude-sonnet-5-5 claude-opus-5-5
    python -m bench.rodar_benchmark --limite 5          # teste rápido
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import os
import statistics
import sys
from datetime import datetime
from pathlib import Path

import anthropic
import httpx
from dotenv import load_dotenv

from agent.assistente import Assistente

PASTA = Path(__file__).resolve().parent
MODELOS_PADRAO = ["claude-haiku-5-5", "claude-sonnet-5-5", "claude-opus-5-5"]


def acertou(chamadas: list[str], esperadas: list[str], opcionais: list[str]) -> bool:
    """Acerto = chamou todas as esperadas e nenhuma fora de esperadas + opcionais."""
    usadas = set(chamadas)
    return set(esperadas) <= usadas <= set(esperadas) | set(opcionais)


def percentil(valores: list[float], p: float) -> float:
    """Percentil pelo método nearest-rank (simples e honesto para amostras pequenas)."""
    if not valores:
        return float("nan")
    ordenados = sorted(valores)
    k = max(0, math.ceil(p / 100 * len(ordenados)) - 1)
    return ordenados[k]


def checar_api() -> None:
    url = os.getenv("API_URL", "http://localhost:8000")
    try:
        httpx.get(f"{url}/saude", timeout=3).raise_for_status()
    except httpx.HTTPError:
        sys.exit(f"A API da distribuidora não respondeu em {url}. "
                 "Suba com: uvicorn api.main:app")


def rodar(modelos: list[str], esforco: str | None, repeticoes: int, limite: int | None) -> list[dict]:
    perguntas = json.loads((PASTA / "perguntas.json").read_text(encoding="utf-8"))
    if limite:
        perguntas = perguntas[:limite]

    client = anthropic.Anthropic()
    linhas = []
    total = len(modelos) * len(perguntas) * repeticoes
    n = 0
    for modelo in modelos:
        for rep in range(repeticoes):
            for q in perguntas:
                n += 1
                assistente = Assistente(client=client, modelo=modelo, esforco=esforco)
                linha = {
                    "modelo": modelo,
                    "esforco": assistente.esforco,
                    "repeticao": rep + 1,
                    "id": q["id"],
                    "categoria": q["categoria"],
                    "pergunta": q["pergunta"],
                    "esperadas": "|".join(q["esperadas"]),
                }
                try:
                    r = assistente.perguntar(q["pergunta"])
                except anthropic.APIError as exc:
                    linha.update(situacao=f"erro_api: {exc}", acertou=False)
                    linhas.append(linha)
                    print(f"[{n}/{total}] {modelo} {q['id']} ERRO: {exc}")
                    continue

                ok = acertou(r.ferramentas_usadas, q["esperadas"], q.get("opcionais", []))
                linha.update(
                    situacao=r.situacao,
                    acertou=ok,
                    ferramentas=" > ".join(r.ferramentas_usadas),
                    modelos_que_responderam="|".join(r.modelos),
                    iteracoes_llm=len(r.chamadas_llm),
                    latencia_total_s=round(r.latencia_total_s, 3),
                    latencia_llm_s=round(r.latencia_llm_s, 3),
                    latencia_ferramentas_s=round(r.latencia_ferramentas_s, 4),
                    input_tokens=r.input_tokens,
                    output_tokens=r.output_tokens,
                    cache_read_tokens=r.cache_read_tokens,
                    custo_usd=r.custo_usd,
                    resposta=r.resposta,
                )
                linhas.append(linha)
                marca = "OK " if ok else "ERR"
                print(f"[{n}/{total}] {marca} {modelo} {q['id']} "
                      f"{r.latencia_total_s:.2f}s {r.ferramentas_usadas}")
    return linhas


def resumir(linhas: list[dict]) -> str:
    cab = ("| Modelo | Esforço | Acerto de ferramenta | Latência p50 | Latência p95 "
           "| Tokens médios (in/out) | Custo médio/pergunta | Custo total |")
    sep = "|---|---|---|---|---|---|---|---|"
    saida = [cab, sep]
    for modelo in dict.fromkeys(l["modelo"] for l in linhas):
        ls = [l for l in linhas if l["modelo"] == modelo]
        validas = [l for l in ls if "latencia_total_s" in l]
        lat = [l["latencia_total_s"] for l in validas]
        custos = [l["custo_usd"] for l in validas if l["custo_usd"] is not None]
        acerto = sum(bool(l["acertou"]) for l in ls) / len(ls)
        tin = statistics.mean(l["input_tokens"] for l in validas) if validas else 0
        tout = statistics.mean(l["output_tokens"] for l in validas) if validas else 0
        saida.append(
            f"| {modelo} | {ls[0]['esforco']} | {acerto:.0%} ({sum(bool(l['acertou']) for l in ls)}/{len(ls)}) "
            f"| {percentil(lat, 50):.2f}s | {percentil(lat, 95):.2f}s "
            f"| {tin:.0f} / {tout:.0f} "
            f"| US$ {statistics.mean(custos) if custos else float('nan'):.5f} "
            f"| US$ {sum(custos):.4f} |"
        )
    return "\n".join(saida)


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    load_dotenv()

    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--modelos", nargs="+", default=MODELOS_PADRAO)
    parser.add_argument("--esforco", choices=["low", "medium", "high", "xhigh", "max"])
    parser.add_argument("--repeticoes", type=int, default=1)
    parser.add_argument("--limite", type=int, help="usar só as N primeiras perguntas")
    args = parser.parse_args()

    checar_api()
    linhas = rodar(args.modelos, args.esforco, args.repeticoes, args.limite)

    pasta_res = PASTA / "resultados"
    pasta_res.mkdir(exist_ok=True)
    carimbo = datetime.now().strftime("%Y%m%d-%H%M%S")

    campos = list(dict.fromkeys(k for l in linhas for k in l))
    with open(pasta_res / f"detalhes-{carimbo}.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=campos)
        w.writeheader()
        w.writerows(linhas)

    tabela = resumir(linhas)
    (pasta_res / f"resumo-{carimbo}.md").write_text(tabela + "\n", encoding="utf-8")

    print("\n" + tabela)
    print(f"\nArquivos salvos em {pasta_res}")
    erros = [l for l in linhas if not l["acertou"]]
    if erros:
        print("\nPerguntas em que a escolha de ferramentas divergiu do esperado:")
        for l in erros:
            print(f"  {l['modelo']} {l['id']}: esperado [{l['esperadas']}], "
                  f"chamou [{l.get('ferramentas', l['situacao'])}]")


if __name__ == "__main__":
    main()
