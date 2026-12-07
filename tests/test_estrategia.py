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


def test_so_segurar_divide_o_saldo_e_migra_o_csv(tmp_path):
    from monitor.ao_vivo import _iniciar_segurar, _migrar_patrimonio, _valor_segurar
    idx = pd.date_range("2026-12-02T18:00", periods=3, freq="h", tz="UTC")
    df1s = {"A-USD": pd.DataFrame({"fechamento": [100.0, 110.0, 120.0]}, index=idx),
            "B-USD": pd.DataFrame({"fechamento": [10.0, 10.0, 5.0]}, index=idx)}
    estado = {"criado_em": "2026-12-02T18:38+00:00", "saldo_inicial": 1000}
    cfg = {"moedas": ["A-USD", "B-USD"], "carteira": {"taxa": 0.0}}
    _iniciar_segurar(estado, cfg, df1s, {"A-USD": 120.0, "B-USD": 5.0})
    assert estado["segurar"] == {"A-USD": 5.0, "B-USD": 50.0}       # 500 em cada, no preço das 18h
    assert _valor_segurar(estado, {"A-USD": 120.0, "B-USD": 5.0}) == 850.0
    assert _valor_segurar(estado, {"A-USD": 120.0}) is None          # falta preço: não inventa valor
    arq = tmp_path / "patrimonio.csv"
    arq.write_text("tempo,patrimonio,caixa\n2026-12-02T18:38+00:00,1000,1000\n2026-12-02T19:05+00:00,1000,1000\n2026-12-01T00:00+00:00,1000,1000\n")
    _migrar_patrimonio(arq, estado, df1s)
    linhas = arq.read_text().splitlines()
    assert linhas[0] == "tempo,patrimonio,caixa,segurar"
    assert linhas[1].endswith(",1000.0") and linhas[2].endswith(",1050.0") and linhas[3].endswith(",")


def test_resumo_sai_na_primeira_rodada_depois_da_hora():
    from datetime import datetime, timezone
    from monitor.ao_vivo import hora_do_resumo
    d = lambda h: datetime(2026, 12, 7, h, 59, tzinfo=timezone.utc)
    assert not hora_do_resumo(d(10), 11, "2026-12-06")   # antes da hora
    assert hora_do_resumo(d(12), 11, "2026-12-06")       # rodada atrasada ainda manda
    assert not hora_do_resumo(d(20), 11, "2026-12-07")   # já mandou hoje
