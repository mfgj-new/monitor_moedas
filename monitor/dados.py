"""Baixa velas (candles) de 1h da API pública da Coinbase, sem chave."""
from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone

import pandas as pd
import requests

BASE = "https://api.exchange.coinbase.com"
MAX_POR_PEDIDO = 300  # limite da Coinbase por requisição
COLUNAS = ["abertura", "maxima", "minima", "fechamento", "volume"]


def inicio_hora_atual() -> datetime:
    """Começo da vela de 1h que ainda está aberta (tudo antes disso está fechado)."""
    return datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)


def baixar_velas(produto: str, horas: int, fim: datetime | None = None,
                 sessao: requests.Session | None = None) -> pd.DataFrame:
    """Velas de 1h já fechadas das últimas `horas` antes de `fim`, da mais antiga para a mais nova."""
    s = sessao or requests.Session()
    fim = fim or inicio_hora_atual()
    inicio = fim - timedelta(hours=horas)
    linhas: list[list[float]] = []
    cursor = fim
    tentativas = 0
    while cursor > inicio:
        ini = max(inicio, cursor - timedelta(hours=MAX_POR_PEDIDO - 1))
        r = s.get(
            f"{BASE}/products/{produto}/candles",
            params={"granularity": 3600, "start": ini.isoformat(), "end": cursor.isoformat()},
            headers={"User-Agent": "monitor-moedas"},
            timeout=20,
        )
        if r.status_code == 429 and tentativas < 5:  # limite de requisições: espera e tenta de novo
            tentativas += 1
            time.sleep(1 + tentativas)
            continue
        r.raise_for_status()
        tentativas = 0
        linhas += r.json()
        cursor = ini - timedelta(hours=1)
        time.sleep(0.2)

    # Coinbase devolve [tempo, mínima, máxima, abertura, fechamento, volume]
    df = pd.DataFrame(linhas, columns=["tempo", "minima", "maxima", "abertura", "fechamento", "volume"])
    df["tempo"] = pd.to_datetime(df["tempo"], unit="s", utc=True)
    df = df.drop_duplicates("tempo").set_index("tempo").sort_index()
    df = df[(df.index >= inicio) & (df.index < fim)]  # tira a vela ainda aberta
    return df[COLUNAS].astype(float)


def agrupar(df_1h: pd.DataFrame, horas: int, fim: datetime | None = None) -> pd.DataFrame:
    """Junta velas de 1h em velas de `horas` horas, mantendo só as que já fecharam."""
    if horas == 1:
        return df_1h.copy()
    fim = fim or inicio_hora_atual()
    regra = f"{horas}h"
    g = df_1h.resample(regra, origin="epoch", label="left", closed="left").agg(
        {"abertura": "first", "maxima": "max", "minima": "min", "fechamento": "last", "volume": "sum"}
    )
    g = g.dropna()
    fechadas = g.index + pd.Timedelta(hours=horas) <= pd.Timestamp(fim)
    return g[fechadas]
