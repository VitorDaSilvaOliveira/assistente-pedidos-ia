"""Benchmark: acerto na escolha de ferramentas, latência e custo por modelo.

ATENÇÃO: com modelos Claude, cada execução faz chamadas reais (e pagas) à API da
Anthropic. Com as 25 perguntas e os 3 modelos, o custo costuma ficar em centavos de
dólar; confira o resumo impresso ao final. Modelos "ollama/..." rodam localmente, de graça.

Pré-requisito: a API da distribuidora rodando (uvicorn api.main:app).

Uso:
    python -m bench.rodar_benchmark
    python -m bench.rodar_benchmark --modelos claude-haiku-5-5 claude-sonnet-5-5 claude-opus-5-5
    python -m bench.rodar_benchmark --limite 5          # teste rápido
    python -m bench.rodar_benchmark --modelos ollama/qwen3:4b   # grátis
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import os
import statistics
import sys
from collections.abc import Callable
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


def acertou_pergunta(chamadas: list[str], pergunta: dict) -> bool:
    """Aceita o caminho principal ou qualquer um dos caminhos em "alternativas".

    Ex.: "o Hotel Vista Serra tem pedido em transporte?" pode ser respondida com
    listar_pedidos_cliente OU com buscar_pedidos(cliente, status). As duas estão certas.
    """
    caminhos = [pergunta, *pergunta.get("alternativas", [])]
    return any(acertou(chamadas, c["esperadas"], c.get("opcionais", [])) for c in caminhos)


def percentil(valores: list[float], p: float) -> float:
    """Percentil pelo método nearest-rank (simples e honesto para amostras pequenas)."""
    if not valores:
        return float("nan")
    ordenados = sorted(valores)
    k = max(0, math.ceil(p / 100 * len(ordenados)) - 1)
    return ordenados[k]


def checar_api() -> None:
    url = os.getenv("API_URL", "http://127.0.0.1:8000")
    try:
        httpx.get(f"{url}/saude", timeout=3).raise_for_status()
    except httpx.HTTPError:
        sys.exit(f"A API da distribuidora não respondeu em {url}. "
                 "Suba com: uvicorn api.main:app")


CAMPOS_CSV = [
    "modelo", "esforco", "repeticao", "id", "categoria", "pergunta", "esperadas",
    "situacao", "acertou", "ferramentas", "modelos_que_responderam", "iteracoes_llm",
    "latencia_total_s", "latencia_llm_s", "latencia_ferramentas_s",
    "input_tokens", "output_tokens", "cache_read_tokens", "custo_usd", "resposta",
]


def rodar(
    modelos: list[str],
    esforco: str | None,
    repeticoes: int,
    limite: int | None,
    ao_registrar: Callable[[dict], None] = lambda linha: None,
) -> list[dict]:
    """Roda as perguntas e chama `ao_registrar` a cada resultado (para salvar na hora)."""
    perguntas = json.loads((PASTA / "perguntas.json").read_text(encoding="utf-8"))
    if limite:
        perguntas = perguntas[:limite]

    # Só cria o cliente da Anthropic (e exige a chave) se algum modelo Claude for usado.
    usa_claude = any(not m.startswith("ollama/") for m in modelos)
    client = anthropic.Anthropic() if usa_claude else None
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
                    "esforco": assistente.provedor.descricao_esforco,
                    "repeticao": rep + 1,
                    "id": q["id"],
                    "categoria": q["categoria"],
                    "pergunta": q["pergunta"],
                    "esperadas": "|".join(q["esperadas"]),
                }
                try:
                    r = assistente.perguntar(q["pergunta"])
                except (anthropic.APIError, httpx.HTTPError) as exc:
                    linha.update(situacao=f"erro_api: {exc}", acertou=False)
                    linhas.append(linha)
                    ao_registrar(linha)
                    print(f"[{n}/{total}] {modelo} {q['id']} ERRO: {exc}", flush=True)
                    continue

                ok = acertou_pergunta(r.ferramentas_usadas, q)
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
                ao_registrar(linha)
                marca = "OK " if ok else "ERR"
                print(f"[{n}/{total}] {marca} {modelo} {q['id']} "
                      f"{r.latencia_total_s:.2f}s {r.ferramentas_usadas}", flush=True)
    return linhas


def resumir(linhas: list[dict]) -> str:
    cab = ("| Modelo | Esforço | Acerto de ferramenta | Latência p50 | Latência p95 "
           "| Tokens médios (in/out) | Custo médio/pergunta | Custo total |")
    sep = "|---|---|---|---|---|---|---|---|"
    saida = [cab, sep]
    for modelo, esforco in dict.fromkeys((l["modelo"], l["esforco"]) for l in linhas):
        ls = [l for l in linhas if l["modelo"] == modelo and l["esforco"] == esforco]
        validas = [l for l in ls if "latencia_total_s" in l]
        lat = [l["latencia_total_s"] for l in validas]
        custos = [l["custo_usd"] for l in validas if l["custo_usd"] is not None]
        acerto = sum(bool(l["acertou"]) for l in ls) / len(ls)
        tin = statistics.mean(l["input_tokens"] for l in validas) if validas else 0
        tout = statistics.mean(l["output_tokens"] for l in validas) if validas else 0
        saida.append(
            f"| {modelo} | {esforco} | {acerto:.0%} ({sum(bool(l['acertou']) for l in ls)}/{len(ls)}) "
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

    pasta_res = PASTA / "resultados"
    pasta_res.mkdir(exist_ok=True)
    carimbo = datetime.now().strftime("%Y%m%d-%H%M%S")
    caminho_csv = pasta_res / f"detalhes-{carimbo}.csv"
    print(f"Salvando cada resultado em {caminho_csv}\n", flush=True)

    # O CSV é gravado linha a linha: se a execução for interrompida (Ctrl+C, queda
    # de energia, timeout), o que já rodou não se perde.
    linhas: list[dict] = []
    with open(caminho_csv, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=CAMPOS_CSV, extrasaction="ignore")
        w.writeheader()

        def registrar(linha: dict) -> None:
            linhas.append(linha)
            w.writerow(linha)
            f.flush()

        try:
            rodar(args.modelos, args.esforco, args.repeticoes, args.limite, registrar)
        except KeyboardInterrupt:
            print("\nInterrompido. Resumindo o que já foi executado...")

    if not linhas:
        return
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
