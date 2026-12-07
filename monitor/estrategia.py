"""Regras de compra e venda. As mesmas funções rodam no backtest e no paper trading ao vivo."""
from __future__ import annotations

import pandas as pd

from .carteira import Carteira


def _quando(t: pd.Timestamp, horas: int) -> str:
    """Horário em que a vela fechou (é quando a decisão é tomada)."""
    return (t + pd.Timedelta(hours=horas)).strftime("%Y-%m-%d %H:%M UTC")


def passo(carteira: Carteira, velas: dict[str, pd.DataFrame], t: pd.Timestamp, p: dict,
          horas: int) -> list[dict]:
    """Processa a vela que começa em `t` em todas as moedas. Primeiro as saídas, depois as entradas
    (assim o caixa liberado já pode ser usado)."""
    eventos: list[dict] = []
    quando = _quando(t, horas)
    linhas = {m: df.loc[t] for m, df in velas.items() if t in df.index}
    precos = {m: float(v["fechamento"]) for m, v in linhas.items()}

    # 1) saídas e atualização do stop móvel
    for moeda, v in linhas.items():
        pos = carteira.posicoes.get(moeda)
        if pos is None:
            continue
        if v["minima"] <= pos.stop:
            preco = min(v["abertura"], pos.stop)  # se abriu abaixo do stop (gap), sai na abertura
            eventos.append(carteira.vender(moeda, preco, quando, f"stop em {pos.stop:,.4g}"))
        elif pd.notna(v["canal_baixo"]) and v["fechamento"] < v["canal_baixo"]:
            eventos.append(carteira.vender(moeda, v["fechamento"], quando,
                                           f"fechou abaixo da mínima de {p['canal_saida']} velas"))
        else:
            pos.stop = max(pos.stop, v["fechamento"] - p["atr_stop"] * v["atr"])

    # 2) entradas
    for moeda, v in linhas.items():
        if moeda in carteira.posicoes or pd.isna(v["canal_alto"]):
            continue
        rompeu = v["fechamento"] > v["canal_alto"]
        tendencia = v["fechamento"] > v["ema_tendencia"]
        if rompeu and tendencia and v["rsi"] < p["rsi_maximo"]:
            stop = v["fechamento"] - p["atr_stop"] * v["atr"]
            motivo = (f"rompeu a máxima de {p['canal_entrada']} velas, acima da EMA {p['ema_tendencia']}, "
                      f"RSI {v['rsi']:.0f}")
            ev = carteira.comprar(moeda, v["fechamento"], stop, quando, motivo, precos)
            if ev:
                eventos.append(ev)
    return [e for e in eventos if e]


def passo_volta_media(carteira: Carteira, velas: dict[str, pd.DataFrame], t: pd.Timestamp, p: dict,
                      horas: int) -> list[dict]:
    """Estratégia "volta à média": compra quando a moeda cai demais em pouco tempo (RSI abaixo de
    `rsi_entrada`) mas segue acima da média longa, e vende quando o RSI volta acima de `rsi_saida`,
    no stop fixo (entrada − atr_stop × ATR) ou depois de `max_velas` velas sem voltar."""
    eventos: list[dict] = []
    quando = _quando(t, horas)
    linhas = {m: df.loc[t] for m, df in velas.items() if t in df.index}
    precos = {m: float(v["fechamento"]) for m, v in linhas.items()}
    fim_vela = t + pd.Timedelta(hours=horas)

    # 1) saídas (o stop não se move nesta estratégia)
    for moeda, v in linhas.items():
        pos = carteira.posicoes.get(moeda)
        if pos is None:
            continue
        entrou = pd.Timestamp(pos.entrada_em.replace(" UTC", ""), tz="UTC")
        velas_dentro = int((fim_vela - entrou) / pd.Timedelta(hours=horas))
        if v["minima"] <= pos.stop:
            preco = min(v["abertura"], pos.stop)
            eventos.append(carteira.vender(moeda, preco, quando, f"stop em {pos.stop:,.4g}"))
        elif v["rsi"] > p["rsi_saida"]:
            eventos.append(carteira.vender(moeda, v["fechamento"], quando,
                                           f"RSI voltou a {v['rsi']:.0f} (acima de {p['rsi_saida']})"))
        elif velas_dentro >= p["max_velas"]:
            eventos.append(carteira.vender(moeda, v["fechamento"], quando,
                                           f"{p['max_velas']} velas sem voltar à média"))

    # 2) entradas
    for moeda, v in linhas.items():
        if moeda in carteira.posicoes or pd.isna(v["ema_tendencia"]):
            continue
        if v["rsi"] < p["rsi_entrada"] and v["fechamento"] > v["ema_tendencia"]:
            stop = v["fechamento"] - p["atr_stop"] * v["atr"]
            motivo = (f"RSI caiu a {v['rsi']:.0f} (abaixo de {p['rsi_entrada']}), ainda acima da "
                      f"EMA {p['ema_tendencia']}")
            ev = carteira.comprar(moeda, v["fechamento"], stop, quando, motivo, precos)
            if ev:
                eventos.append(ev)
    return [e for e in eventos if e]


def estrategias(cfg: dict) -> dict:
    """Estratégias ligadas: a principal ("rompimento", blocos `estrategia` e `tempo_grafico_horas`) e as
    do bloco `paralelas` com `ativa: true`. Cada uma: {nome, tipo, horas, p, calcular, passo}."""
    from .indicadores import calcular, calcular_volta_media
    calc = {"rompimento": calcular, "volta_media": calcular_volta_media}
    funcs = {"rompimento": passo, "volta_media": passo_volta_media}
    todas = {"rompimento": {"nome": "rompimento com tendência", "tipo": "rompimento",
                            "horas": cfg["tempo_grafico_horas"], "p": cfg["estrategia"],
                            "calcular": calcular, "passo": passo}}
    for chave, e in (cfg.get("paralelas") or {}).items():
        if not e.get("ativa"):
            continue
        tipo = e.get("tipo", "rompimento")
        todas[chave] = {"nome": e.get("nome", chave), "tipo": tipo,
                        "horas": e.get("tempo_grafico_horas", cfg["tempo_grafico_horas"]),
                        "p": e["parametros"], "calcular": calc[tipo], "passo": funcs[tipo]}
    return todas
