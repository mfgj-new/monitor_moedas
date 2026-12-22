"""Uso:
  python -m monitor rodar              # uma rodada do paper trading (rodar de hora em hora)
  python -m monitor rodar --resumo     # idem, e manda o resumo da carteira agora
  python -m monitor backtest --dias 365 [--ate 2025-06-01] [--estrategia rompimento_diario]
  python -m monitor testar-telegram
  python -m monitor contexto SOL-USD [ETH-USD ...]   # testa o agente de contexto
  python -m monitor arbitragem --dados arbitragem/dados [--resumo-so]   # teste de arbitragem entre corretoras
"""
from __future__ import annotations

import argparse
from pathlib import Path

import yaml

RAIZ = Path(__file__).resolve().parent.parent


def main() -> None:
    ap = argparse.ArgumentParser(prog="monitor", description="Monitor de moedas com paper trading")
    ap.add_argument("--config", default=RAIZ / "config.yaml", type=Path)
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("rodar", help="uma rodada do paper trading")
    r.add_argument("--dados", default=RAIZ / "dados", type=Path, help="pasta do estado e do histórico")
    r.add_argument("--resumo", action="store_true", help="manda o resumo da carteira mesmo fora do horário")
    b = sub.add_parser("backtest", help="testa a estratégia no histórico")
    b.add_argument("--dias", type=int, default=365)
    b.add_argument("--ate", help="data final AAAA-MM-DD (padrão: agora)")
    b.add_argument("--saida", type=Path, default=RAIZ / "backtest")
    b.add_argument("--estrategia", default="rompimento",
                   help="rompimento (a principal) ou o nome de uma das `paralelas` do config.yaml")
    sub.add_parser("testar-telegram", help="manda uma mensagem de teste")
    c = sub.add_parser("contexto", help="pede ao Claude o contexto de notícias das moedas")
    c.add_argument("moedas", nargs="+")
    ar = sub.add_parser("arbitragem", help="teste de arbitragem entre corretoras (só leitura)")
    ar.add_argument("--dados", default=RAIZ / "dados", type=Path)
    ar.add_argument("--resumo-so", action="store_true", help="só refaz o resumo, sem coletar")
    a = ap.parse_args()

    cfg = yaml.safe_load(a.config.read_text())
    if a.cmd == "arbitragem":
        from .arbitragem import rodar as rodar_arb
        rodar_arb(cfg, a.dados, a.resumo_so)
    elif a.cmd == "rodar":
        from .ao_vivo import rodar
        rodar(cfg, a.dados, forcar_resumo=a.resumo)
    elif a.cmd == "backtest":
        from .backtest import rodar_backtest
        if a.estrategia in (cfg.get("paralelas") or {}):
            cfg["paralelas"][a.estrategia]["ativa"] = True  # backtest vale mesmo para as desligadas
        rodar_backtest(cfg, a.dias, a.ate, a.saida, a.estrategia)
    elif a.cmd == "testar-telegram":
        from .alertas import enviar, telegram_configurado
        if not telegram_configurado():
            print("Defina TELEGRAM_TOKEN e TELEGRAM_CHAT_ID (veja o README).")
        enviar("👋 Teste do monitor de moedas: se chegou aqui, os alertas vão funcionar.")
    elif a.cmd == "contexto":
        from .alertas import fmt_pct, fmt_usd
        from .ao_vivo import _variacoes
        from .contexto import ativo, explicar
        from .dados import baixar_velas
        if not ativo(cfg):
            raise SystemExit("Defina ANTHROPIC_API_KEY (e contexto.ativo: true no config.yaml).")
        situacoes = {}
        for m in a.moedas:
            df1 = baixar_velas(m, 200)
            v24, v7 = _variacoes(df1)
            situacoes[m] = (f"preço {fmt_usd(df1['fechamento'].iloc[-1])}, 24h {fmt_pct(v24)}, "
                            f"7 dias {fmt_pct(v7)}")
        print(explicar(situacoes, cfg) or "(sem resposta)")


if __name__ == "__main__":
    main()
