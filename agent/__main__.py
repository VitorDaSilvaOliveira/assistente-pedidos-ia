"""Chat no terminal com o assistente.

Uso:
    python -m agent                               # modo conversa
    python -m agent "Qual o status do pedido 1005?"  # pergunta única
    python -m agent --modelo claude-haiku-5-5 --debug
    python -m agent --modelo ollama/qwen3:4b          # modelo local, grátis
"""

from __future__ import annotations

import argparse
import json
import sys

import anthropic
import httpx
from dotenv import load_dotenv

from agent.assistente import Assistente, Resultado


def resumo_metricas(r: Resultado) -> str:
    custo = f"US$ {r.custo_usd:.5f}" if r.custo_usd is not None else "custo desconhecido"
    ferramentas = ", ".join(r.ferramentas_usadas) or "nenhuma"
    return (
        f"[{r.latencia_total_s:.2f}s total | LLM {r.latencia_llm_s:.2f}s em "
        f"{len(r.chamadas_llm)} chamada(s) | ferramentas {r.latencia_ferramentas_s:.3f}s: "
        f"{ferramentas} | tokens {r.input_tokens} in / {r.output_tokens} out "
        f"({r.cache_read_tokens} do cache) | {custo} | {', '.join(r.modelos)}]"
    )


def responder(assistente: Assistente, pergunta: str, debug: bool) -> None:
    historico = len(assistente.mensagens)
    local = assistente.modelo.startswith("ollama/")
    print("(pensando" + (", o modelo local pode levar alguns minutos" if local else "")
          + "... Ctrl+C cancela a pergunta)", flush=True)
    try:
        r = assistente.perguntar(pergunta)
    except KeyboardInterrupt:
        # Desfaz a pergunta pela metade, para a próxima não herdar um histórico quebrado.
        del assistente.mensagens[historico:]
        print("\n(pergunta cancelada)\n")
        return
    except httpx.TimeoutException:
        del assistente.mensagens[historico:]
        print("O modelo demorou demais para responder. Tente uma pergunta mais simples.\n")
        return
    except anthropic.AuthenticationError:
        sys.exit("Chave da API inválida. Confira ANTHROPIC_API_KEY no arquivo .env.")
    except anthropic.APIConnectionError:
        print("Sem conexão com a API da Anthropic. Tente novamente.\n")
        return
    except anthropic.APIStatusError as exc:
        print(f"Erro da API da Anthropic ({exc.status_code}): {exc.message}\n")
        return
    except httpx.ConnectError:
        print("Não consegui conectar. Confira se o Ollama está rodando (ollama serve) "
              "e se o modelo foi baixado (ollama pull <modelo>).\n")
        return
    except httpx.HTTPStatusError as exc:
        print(f"Erro do Ollama ({exc.response.status_code}): {exc.response.text}\n")
        return

    print(f"\nAssistente: {r.resposta}")
    print(resumo_metricas(r))
    if debug:
        for c in r.chamadas_ferramentas:
            status = "ERRO" if c.erro else "ok"
            print(f"  -> {c.nome}({json.dumps(c.entrada, ensure_ascii=False)}) "
                  f"{c.duracao_s * 1000:.0f} ms [{status}]")
    print()


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    load_dotenv()

    parser = argparse.ArgumentParser(description="Assistente de pedidos e estoque")
    parser.add_argument("pergunta", nargs="*", help="pergunta única (sem ela, abre o chat)")
    parser.add_argument(
        "--modelo",
        help="ex.: claude-opus-5-5, claude-sonnet-5-5, claude-haiku-5-5 ou ollama/qwen3:4b",
    )
    parser.add_argument("--esforco", choices=["low", "medium", "high", "xhigh", "max"])
    parser.add_argument("--debug", action="store_true", help="mostra cada chamada de ferramenta")
    args = parser.parse_args()

    assistente = Assistente(modelo=args.modelo, esforco=args.esforco)

    if args.pergunta:
        responder(assistente, " ".join(args.pergunta), args.debug)
        return

    print(f"Assistente da Distribuidora Horizonte ({assistente.modelo}, esforço "
          f"{assistente.esforco}). Digite 'sair' para encerrar ou 'nova' para nova conversa.\n")
    while True:
        try:
            pergunta = input("Você: ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if pergunta.lower() in {"sair", "exit", "quit"}:
            break
        if pergunta.lower() == "nova":
            assistente.nova_conversa()
            print("(conversa reiniciada)\n")
            continue
        if pergunta:
            responder(assistente, pergunta, args.debug)


if __name__ == "__main__":
    main()
