"""Agente de contexto: quando sai uma compra, venda ou alerta, o Claude pesquisa as notícias na web
e escreve um resumo curto do motivo provável. Só roda se ANTHROPIC_API_KEY estiver definida."""
from __future__ import annotations

import os

import anthropic

INSTRUCOES = """Você é um analista que explica movimentos de criptomoedas para um iniciante brasileiro.
Recebe moedas que acabaram de ter um movimento relevante e pesquisa na web notícias das últimas 72 horas
que expliquem o movimento.

Para cada moeda, responda em português, em texto simples (sem markdown, sem tabelas):
<MOEDA>: até 3 frases curtas com o motivo provável e a fonte entre parênteses (só o nome do site).
Se o movimento acompanha o mercado todo (por exemplo, o bitcoin puxando tudo), diga isso em vez de
repetir a mesma notícia para cada moeda.
Se não achar um motivo claro, diga "sem notícia clara: parece movimento técnico ou do mercado em geral".
Termine com uma linha "De olho:" com um evento ou nível de preço que vale acompanhar nos próximos dias.

Não recomende comprar nem vender: as decisões já são tomadas por regras fixas. Sem frases de enchimento."""


def ativo(cfg: dict) -> bool:
    return bool(cfg.get("contexto", {}).get("ativo", True) and os.environ.get("ANTHROPIC_API_KEY"))


def explicar(situacoes: dict[str, str], cfg: dict) -> str | None:
    """`situacoes`: {moeda: descrição do que aconteceu, com preço e variações}.
    Devolve o resumo, ou None se o agente estiver desligado ou falhar (o monitor segue sem ele)."""
    if not situacoes or not ativo(cfg):
        return None
    c = cfg.get("contexto", {})
    client = anthropic.Anthropic(max_retries=3, timeout=300)
    pedido = "Moedas com movimento relevante agora:\n" + "\n".join(
        f"- {m}: {txt}" for m, txt in situacoes.items())
    mensagens: list[dict] = [{"role": "user", "content": pedido}]
    try:
        for _ in range(4):  # pesquisas longas podem pausar (pause_turn); retoma até 3 vezes
            resp = client.beta.messages.create(
                model=c.get("modelo", "claude-opus-5-5"),
                max_tokens=16000,
                system=INSTRUCOES,
                output_config={"effort": c.get("esforco", "medium")},
                tools=[{"type": "web_search_20260209", "name": "web_search",
                        "max_uses": c.get("max_buscas", 5)}],
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",  # se o modelo recusar, a API tenta outro modelo automaticamente
                messages=mensagens,
            )
            if resp.stop_reason != "pause_turn":
                break
            mensagens = [mensagens[0], {"role": "assistant", "content": resp.content}]
    except anthropic.AuthenticationError:
        print("[contexto] ANTHROPIC_API_KEY inválida")
        return None
    except anthropic.RateLimitError:
        print("[contexto] limite de uso da API atingido; tenta na próxima rodada")
        return None
    except anthropic.APIStatusError as e:
        print(f"[contexto] erro da API {e.status_code}: {e.message}")
        return None
    except anthropic.APIConnectionError:
        print("[contexto] sem conexão com a API")
        return None

    if resp.stop_reason == "refusal":
        print("[contexto] o modelo recusou o pedido")
        return None
    texto = "".join(b.text for b in resp.content if b.type == "text").strip()
    return texto or None
