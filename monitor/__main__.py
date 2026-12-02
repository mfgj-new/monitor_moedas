"""Uso:
  python -m monitor rodar              # uma rodada do paper trading (rodar de hora em hora)
  python -m monitor rodar --resumo     # idem, e manda o resumo da carteira agora
  python -m monitor backtest --dias 365 [--ate 2025-06-01]
  python -m monitor testar-telegram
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
    sub.add_parser("testar-telegram", help="manda uma mensagem de teste")
    a = ap.parse_args()

    cfg = yaml.safe_load(a.config.read_text())
    if a.cmd == "rodar":
        from .ao_vivo import rodar
        rodar(cfg, a.dados, forcar_resumo=a.resumo)
    elif a.cmd == "backtest":
        from .backtest import rodar_backtest
        rodar_backtest(cfg, a.dias, a.ate, a.saida)
    elif a.cmd == "testar-telegram":
        from .alertas import enviar, telegram_configurado
        if not telegram_configurado():
            print("Defina TELEGRAM_TOKEN e TELEGRAM_CHAT_ID (veja o README).")
        enviar("👋 Teste do monitor de moedas: se chegou aqui, os alertas vão funcionar.")


if __name__ == "__main__":
    main()
