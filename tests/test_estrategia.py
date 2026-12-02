"""Testes com velas inventadas (não precisam de internet). Rode: python -m pytest"""
import pandas as pd

from monitor.carteira import Carteira
from monitor.estrategia import passo
from monitor.indicadores import calcular

P = {"canal_entrada": 3, "canal_saida": 2, "ema_tendencia": 3, "rsi_periodo": 3, "rsi_maximo": 101,
     "atr_periodo": 3, "atr_stop": 2.0}
CFG = {"saldo_inicial": 1000, "taxa": 0.001, "deslize": 0.0, "risco_por_operacao": 0.01,
       "max_por_moeda": 0.5, "valor_minimo": 10}


def velas(fechamentos, minimas=None):
    idx = pd.date_range("2025-01-01", periods=len(fechamentos), freq="4h", tz="UTC")
    f = pd.Series(fechamentos, index=idx, dtype=float)
    df = pd.DataFrame({"abertura": f.shift().fillna(f.iloc[0]), "maxima": f + 1,
                       "minima": f - 1 if minimas is None else pd.Series(minimas, index=idx, dtype=float),
                       "fechamento": f, "volume": 1.0})
    return calcular(df, P)


def rodar(df):
    cart = Carteira.nova(CFG)
    eventos = []
    for t in df.index:
        eventos += passo(cart, {"X": df}, t, P, 4)
    return cart, eventos


def test_compra_no_rompimento_e_respeita_teto():
    cart, ev = rodar(velas([100, 100, 100, 100, 100, 110]))
    assert [e["lado"] for e in ev] == ["compra"]
    assert ev[0]["valor"] <= 1000 * CFG["max_por_moeda"] * 1.001 + 1e-6
    assert cart.caixa + ev[0]["valor"] == 1000


def test_stop_com_gap_sai_na_abertura():
    fech = [100, 100, 100, 100, 100, 110, 60]
    df = velas(fech, minimas=[f - 1 for f in fech])
    df.iloc[-1, df.columns.get_loc("abertura")] = 60  # a última vela já abre muito abaixo do stop
    cart, ev = rodar(df)
    venda = ev[-1]
    assert venda["lado"] == "venda" and "stop" in venda["motivo"]
    assert venda["preco"] == 60  # sai na abertura, não no stop (que não foi possível)
    assert not cart.posicoes


def test_sem_tendencia_nao_compra():
    _, ev = rodar(velas([100, 100, 100, 100, 100, 100]))
    assert ev == []


def test_carteira_ida_e_volta():
    c = Carteira.nova(CFG)
    c.comprar("X", 100, 90, "t", "teste", {})
    c2 = Carteira.de_dict(c.para_dict())
    assert c2.posicoes["X"].qtd == c.posicoes["X"].qtd and c2.caixa == c.caixa


def test_contexto_desligado_sem_chave(monkeypatch):
    from monitor.contexto import explicar
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    assert explicar({"BTC-USD": "caiu 9%"}, {"contexto": {"ativo": True}}) is None
