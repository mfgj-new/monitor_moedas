"""Contas do teste de arbitragem com livros inventados (sem internet)."""
from monitor.arbitragem import comprar, melhor_oportunidade, vender

CFG = {"valor_usd": 1000, "taxa_taker": {"a": 0.001, "b": 0.001}, "taxa_saque": {"X": {"a": 0.5, "b": 0.5}}}


def test_comprar_anda_pelo_livro():
    # 500 dólares a 100 (5 un) + 500 dólares a 125 (4 un) = 9 unidades
    assert abs(comprar([(125, 10), (100, 5)], 1000) - 9) < 1e-9
    assert comprar([(100, 1)], 1000) is None  # livro raso


def test_vender_anda_pelo_livro():
    assert abs(vender([(90, 5), (100, 2)], 4) - (200 + 180)) < 1e-9
    assert vender([(100, 1)], 2) is None


def test_melhor_oportunidade_desconta_taxas_e_saque():
    livros = {"a": ([(100, 100)], [(99, 100)]), "b": ([(103, 100)], [(102, 100)])}
    m = melhor_oportunidade(livros, CFG, "X")
    assert (m["compra"], m["venda"]) == ("a", "b")
    assert abs(m["bruto"] - 0.02) < 1e-9
    esperado = 10 * 0.999 * 102 * 0.999 / 1000 - 1  # 10 un, taxa na compra e na venda
    assert abs(m["liquido_saldo"] - esperado) < 1e-9
    assert m["liquido_transfer"] < m["liquido_saldo"]  # saque de 0,5 un come o ganho
