"""Envio de mensagens: Telegram se estiver configurado, senão só imprime no terminal."""
from __future__ import annotations

import os

import requests


def fmt_usd(x: float) -> str:
    """$1.234,56 (casas decimais extras para moedas baratas)."""
    casas = 2 if abs(x) >= 1 else 4
    s = f"{abs(x):,.{casas}f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"{'-' if x < 0 else ''}${s}"


def fmt_pct(x: float) -> str:
    return f"{x * 100:+.1f}%".replace(".", ",")


def telegram_configurado() -> bool:
    return bool(os.environ.get("TELEGRAM_TOKEN") and os.environ.get("TELEGRAM_CHAT_ID"))


def enviar(texto: str) -> None:
    """Manda `texto` para o Telegram (variáveis TELEGRAM_TOKEN e TELEGRAM_CHAT_ID) e imprime no terminal."""
    print(texto)
    print("-" * 40)
    if not telegram_configurado():
        return
    token, chat = os.environ["TELEGRAM_TOKEN"], os.environ["TELEGRAM_CHAT_ID"]
    for i in range(0, len(texto), 4000):  # limite do Telegram por mensagem
        r = requests.post(f"https://api.telegram.org/bot{token}/sendMessage",
                          json={"chat_id": chat, "text": texto[i:i + 4000],
                                "disable_web_page_preview": True},
                          timeout=20)
        if not r.ok:
            print(f"[telegram] falhou: {r.status_code} {r.text[:200]}")
