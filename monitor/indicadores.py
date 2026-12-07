"""Indicadores técnicos calculados com pandas."""
from __future__ import annotations

import pandas as pd


def ema(serie: pd.Series, n: int) -> pd.Series:
    return serie.ewm(span=n, adjust=False).mean()


def rsi(serie: pd.Series, n: int = 14) -> pd.Series:
    delta = serie.diff()
    ganho = delta.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    perda = (-delta.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean()
    rs = ganho / perda.replace(0, float("nan"))
    return (100 - 100 / (1 + rs)).fillna(100)


def atr(df: pd.DataFrame, n: int = 14) -> pd.Series:
    fech_ant = df["fechamento"].shift()
    tr = pd.concat(
        [df["maxima"] - df["minima"], (df["maxima"] - fech_ant).abs(), (df["minima"] - fech_ant).abs()],
        axis=1,
    ).max(axis=1)
    return tr.ewm(alpha=1 / n, adjust=False).mean()


def calcular(df: pd.DataFrame, p: dict) -> pd.DataFrame:
    """Acrescenta ao DataFrame as colunas que a estratégia usa."""
    df = df.copy()
    df["ema_tendencia"] = ema(df["fechamento"], p["ema_tendencia"])
    df["rsi"] = rsi(df["fechamento"], p["rsi_periodo"])
    df["atr"] = atr(df, p["atr_periodo"])
    # canais olham só as velas ANTERIORES (shift) para não usar a vela atual contra ela mesma
    df["canal_alto"] = df["maxima"].rolling(p["canal_entrada"]).max().shift()
    df["canal_baixo"] = df["minima"].rolling(p["canal_saida"]).min().shift()
    return df


def calcular_volta_media(df: pd.DataFrame, p: dict) -> pd.DataFrame:
    """Colunas da estratégia "volta à média": tendência longa, RSI e ATR."""
    df = df.copy()
    df["ema_tendencia"] = ema(df["fechamento"], p["ema_tendencia"])
    df["rsi"] = rsi(df["fechamento"], p["rsi_periodo"])
    df["atr"] = atr(df, p["atr_periodo"])
    return df


def velas_de_aquecimento(p: dict) -> int:
    """Quantas velas descartar no começo até os indicadores estabilizarem."""
    return max(p["ema_tendencia"], p.get("canal_entrada", 0), p["atr_periodo"] * 3) + 5
