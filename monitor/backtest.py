"""Roda a estratégia no histórico para ver se ela presta antes de deixar no paper trading."""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from .alertas import fmt_pct, fmt_usd
from .carteira import Carteira
from .dados import agrupar, baixar_velas, inicio_hora_atual
from .estrategia import estrategias
from .indicadores import velas_de_aquecimento


_cache_1h: dict = {}


def _velas_1h(m: str, horas: int, fim) -> pd.DataFrame:
    """Baixa as velas de 1h uma vez só por moeda e período (para comparar estratégias sem baixar de novo)."""
    k = (m, horas, fim)
    if k not in _cache_1h:
        _cache_1h[k] = baixar_velas(m, horas, fim)
    return _cache_1h[k]


def rodar_backtest(cfg: dict, dias: int, ate: str | None = None, saida: Path | None = None,
                   estrategia: str = "rompimento", silencioso: bool = False) -> dict:
    e = estrategias(cfg)[estrategia]
    p, calcular, passo, nome, horas = e["p"], e["calcular"], e["passo"], e["nome"], e["horas"]
    log = (lambda *a, **k: None) if silencioso else print
    fim = (datetime.fromisoformat(ate).replace(tzinfo=timezone.utc) if ate else inicio_hora_atual())
    aquec = max(velas_de_aquecimento(p), 210)  # folga igual para todas (o download é reaproveitado)
    horas_baixar = dias * 24 + aquec * horas

    velas = {}
    for m in cfg["moedas"]:
        log(f"baixando {m} ({horas_baixar} velas de 1h)...")
        velas[m] = calcular(agrupar(_velas_1h(m, horas_baixar, fim), horas, fim), p)

    inicio_teste = pd.Timestamp(fim) - pd.Timedelta(days=dias)
    tempos = sorted(set().union(*(df.index for df in velas.values())))
    tempos = [t for t in tempos if t >= inicio_teste]

    cart = Carteira.nova(cfg["carteira"])
    inicial = cart.caixa
    eventos, curva = [], []
    for t in tempos:
        eventos += passo(cart, velas, t, p, horas)
        precos = {m: float(df.loc[:t, "fechamento"].iloc[-1]) for m, df in velas.items()}
        curva.append((t, cart.patrimonio(precos)))

    curva_s = pd.Series(dict(curva))
    final = curva_s.iloc[-1]
    queda_max = (curva_s / curva_s.cummax() - 1).min()
    vendas = [e for e in eventos if e["lado"] == "venda"]
    ganhos = [e for e in vendas if e["resultado"] > 0]

    # comparação: comprar tudo no começo, dividido igual entre as moedas, e segurar
    taxa = cfg["carteira"]["taxa"]
    segurar = 0.0
    for m, df in velas.items():
        d = df[df.index >= inicio_teste]["fechamento"]
        segurar += inicial / len(velas) * (1 - taxa) ** 2 * d.iloc[-1] / d.iloc[0]
    segurar_curva = sum(
        inicial / len(velas) * df[df.index >= inicio_teste]["fechamento"]
        / df[df.index >= inicio_teste]["fechamento"].iloc[0] for df in velas.values()
    )
    queda_segurar = (segurar_curva / segurar_curva.cummax() - 1).min()

    r = {
        "periodo": f"{tempos[0]:%Y-%m-%d} até {fim:%Y-%m-%d}",
        "inicial": inicial, "final": final, "retorno": final / inicial - 1, "queda_max": queda_max,
        "operacoes": len(vendas), "acerto": len(ganhos) / len(vendas) if vendas else 0.0,
        "segurar_final": segurar, "segurar_retorno": segurar / inicial - 1, "segurar_queda": queda_segurar,
        "em_aberto": list(cart.posicoes),
    }
    if silencioso:
        return r
    print()
    print(f"Estratégia: {nome}")
    print(f"Período: {r['periodo']} ({dias} dias, velas de {horas}h) — moedas: {', '.join(velas)}")
    print(f"Estratégia : {fmt_usd(inicial)} -> {fmt_usd(final)} ({fmt_pct(r['retorno'])}), "
          f"pior queda {fmt_pct(queda_max)}")
    print(f"Só segurar : {fmt_usd(inicial)} -> {fmt_usd(segurar)} ({fmt_pct(r['segurar_retorno'])}), "
          f"pior queda {fmt_pct(queda_segurar)}")
    print(f"Operações fechadas: {len(vendas)}, acerto {r['acerto'] * 100:.0f}%"
          + (f", ainda abertas: {', '.join(cart.posicoes)}" if cart.posicoes else ""))
    if vendas:
        por_moeda = pd.DataFrame(vendas).groupby("moeda")["resultado"].agg(["count", "sum"])
        for m, linha in por_moeda.iterrows():
            print(f"  {m}: {int(linha['count'])} operações, resultado {fmt_usd(linha['sum'])}")
    if saida:
        saida.mkdir(parents=True, exist_ok=True)
        pd.DataFrame(eventos).to_csv(saida / "operacoes.csv", index=False)
        curva_s.rename("patrimonio").to_csv(saida / "patrimonio.csv")
        print(f"\nOperações e curva salvas em {saida}/")
    return r
