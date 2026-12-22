"""Teste de arbitragem entre corretoras: comprar a moeda numa e vender na outra compensa?

Só lê os livros de ofertas públicos (sem chave, sem dinheiro). A cada amostra, para cada moeda,
simula comprar `valor_usd` dólares na corretora mais barata e vender na mais cara, andando pelo
livro de ofertas (preço médio de verdade para aquele valor, não só o melhor preço) e descontando:
  - taxa de quem toma liquidez (taker) nas duas corretoras;
  - modo "com saldo nas duas": você já tem dólar numa e moeda na outra, então não há transferência
    a cada operação (só um rebalanceamento de vez em quando, que não entra na conta);
  - modo "transferindo": a moeda comprada é sacada para a outra corretora a cada operação
    (taxa de saque descontada; o preço pode mudar durante a transferência, o que não entra na conta).

Uso:
  python -m monitor arbitragem --dados arbitragem/dados            # amostra por `duracao_min` minutos
  python -m monitor arbitragem --dados arbitragem/dados --resumo-so  # só refaz o resumo
"""
from __future__ import annotations

import csv
import json
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

UA = {"User-Agent": "monitor-moedas (teste de arbitragem)"}
COLUNAS = ["tempo", "moeda", "compra", "venda", "preco_compra", "preco_venda",
           "bruto", "liquido_saldo", "liquido_transfer", "melhor_bruto"]


# ---------- livros de ofertas: cada função devolve (asks, bids) como listas [(preço, quantidade)] ----------

def _f(lado):
    return [(float(p), float(q)) for p, q, *_ in lado]


def livro_coinbase(s, par):
    r = s.get(f"https://api.exchange.coinbase.com/products/{par}/book", params={"level": 2}, headers=UA, timeout=15)
    r.raise_for_status(); j = r.json()
    return _f(j["asks"][:200]), _f(j["bids"][:200])


def livro_kraken(s, par):
    r = s.get("https://api.kraken.com/0/public/Depth", params={"pair": par, "count": 200}, headers=UA, timeout=15)
    r.raise_for_status(); j = r.json()
    if j.get("error"):
        raise RuntimeError(", ".join(j["error"]))
    livro = next(iter(j["result"].values()))
    return _f(livro["asks"]), _f(livro["bids"])


def livro_bitstamp(s, par):
    r = s.get(f"https://www.bitstamp.net/api/v2/order_book/{par}/", headers=UA, timeout=15)
    r.raise_for_status(); j = r.json()
    return _f(j["asks"][:200]), _f(j["bids"][:200])


def livro_gemini(s, par):
    r = s.get(f"https://api.gemini.com/v1/book/{par}", params={"limit_bids": 200, "limit_asks": 200}, headers=UA, timeout=15)
    r.raise_for_status(); j = r.json()
    lado = lambda xs: [(float(x["price"]), float(x["amount"])) for x in xs]
    return lado(j["asks"]), lado(j["bids"])


LIVROS = {"coinbase": livro_coinbase, "kraken": livro_kraken, "bitstamp": livro_bitstamp, "gemini": livro_gemini}


# ---------- contas ----------

def comprar(asks, usd):
    """Quantidade de moeda que `usd` dólares compram andando pelos asks (None se o livro não tem fundo)."""
    qtd, resta = 0.0, usd
    for p, q in sorted(asks):
        custo = p * q
        if custo >= resta:
            return qtd + resta / p
        qtd += q; resta -= custo
    return None


def vender(bids, qtd):
    """Dólares recebidos vendendo `qtd` andando pelos bids (None se o livro não tem fundo)."""
    usd, resta = 0.0, qtd
    for p, q in sorted(bids, reverse=True):
        if q >= resta:
            return usd + resta * p
        usd += p * q; resta -= q
    return None


def melhor_oportunidade(livros: dict, cfg: dict, moeda: str):
    """Melhor par (compra numa, vende na outra) para a moeda. livros = {corretora: (asks, bids)}."""
    usd = float(cfg["valor_usd"])
    taxas, saques = cfg["taxa_taker"], (cfg.get("taxa_saque") or {}).get(moeda, {})
    melhor, melhor_bruto = None, None
    for a, (asks_a, _) in livros.items():
        qtd_bruta = comprar(asks_a, usd)
        if not qtd_bruta:
            continue
        qtd = qtd_bruta * (1 - taxas[a])
        for b, (_, bids_b) in livros.items():
            if a == b:
                continue
            receb = vender(bids_b, qtd)
            if receb is None:
                continue
            liq_saldo = receb * (1 - taxas[b]) / usd - 1
            qtd_t = qtd - float(saques.get(a, 0))
            receb_t = vender(bids_b, qtd_t) if qtd_t > 0 else None
            liq_transfer = (receb_t * (1 - taxas[b]) / usd - 1) if receb_t else -1.0
            preco_c, preco_v = usd / qtd_bruta, receb / qtd
            x = {"moeda": moeda, "compra": a, "venda": b, "preco_compra": preco_c, "preco_venda": preco_v,
                 "bruto": preco_v / preco_c - 1, "liquido_saldo": liq_saldo, "liquido_transfer": liq_transfer}
            if melhor is None or x["liquido_saldo"] > melhor["liquido_saldo"]:
                melhor = x
            melhor_bruto = x["bruto"] if melhor_bruto is None else max(melhor_bruto, x["bruto"])
    if melhor:
        melhor["melhor_bruto"] = melhor_bruto  # maior diferença de preço entre quaisquer duas corretoras, antes das taxas
    return melhor


# ---------- coleta ----------

def janela(cfg):
    ini = datetime.fromisoformat(cfg["inicio"].replace("Z", "+00:00"))
    return ini, ini + timedelta(days=float(cfg.get("dias", 7)))


def amostrar(cfg: dict, s: requests.Session, falhas: dict) -> list[dict]:
    linhas, agora = [], datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    for moeda, pares in cfg["moedas"].items():
        livros = {}
        for corretora, par in pares.items():
            if corretora not in cfg["taxa_taker"]:
                continue
            try:
                livros[corretora] = LIVROS[corretora](s, par)
            except Exception as e:  # corretora fora do ar ou par inexistente: segue com as outras
                falhas[f"{corretora} {par}"] = falhas.get(f"{corretora} {par}", 0) + 1
                print(f"aviso: {corretora} {par}: {e}")
            time.sleep(0.3)
        if len(livros) >= 2:
            m = melhor_oportunidade(livros, cfg, moeda)
            if m:
                linhas.append({"tempo": agora, **m})
    return linhas


def gravar(csv_path: Path, linhas: list[dict]):
    novo = not csv_path.exists()
    with csv_path.open("a", newline="") as f:
        w = csv.DictWriter(f, fieldnames=COLUNAS)
        if novo:
            w.writeheader()
        for x in linhas:
            w.writerow({k: (f"{x[k]:.6g}" if isinstance(x[k], float) else x[k]) for k in COLUNAS})


# ---------- resumo (o que o portal mostra) ----------

def resumo(cfg: dict, csv_path: Path, falhas_total: dict) -> dict:
    ini, fim = janela(cfg)
    linhas = []
    if csv_path.exists():
        with csv_path.open() as f:
            linhas = list(csv.DictReader(f))
    for x in linhas:
        for k in ("preco_compra", "preco_venda", "bruto", "liquido_saldo", "liquido_transfer"):
            x[k] = float(x[k])
        x["melhor_bruto"] = float(x.get("melhor_bruto") or x["bruto"])
    limiar, espera = float(cfg.get("limiar_lucro", 0.001)), float(cfg.get("espera_min", 10))
    usd = float(cfg["valor_usd"])
    moedas = []
    for moeda in cfg["moedas"]:
        xs = [x for x in linhas if x["moeda"] == moeda]
        if not xs:
            moedas.append({"moeda": moeda, "amostras": 0}); continue
        n = len(xs)
        pares = {}
        for x in xs:
            pares[f'{x["compra"]}→{x["venda"]}'] = pares.get(f'{x["compra"]}→{x["venda"]}', 0) + 1

        def simular(campo):
            """Opera quando o lucro líquido passa do limiar, no máximo uma vez a cada `espera_min` minutos."""
            ops, lucro, ultima = 0, 0.0, None
            for x in xs:
                t = datetime.fromisoformat(x["tempo"].replace("Z", "+00:00"))
                if x[campo] > limiar and (ultima is None or (t - ultima).total_seconds() >= espera * 60):
                    ops += 1; lucro += x[campo] * usd; ultima = t
            return {"operacoes": ops, "lucro_usd": round(lucro, 2)}

        melhor = max(xs, key=lambda x: x["liquido_saldo"])
        moedas.append({
            "moeda": moeda, "amostras": n,
            "bruto_medio": sum(x["bruto"] for x in xs) / n,
            "bruto_max": max(x["melhor_bruto"] for x in xs),
            "bruto_p95": sorted(x["melhor_bruto"] for x in xs)[int(0.95 * (n - 1))],  # 95% das amostras ficaram abaixo disso
            "liquido_medio_saldo": sum(x["liquido_saldo"] for x in xs) / n,
            "pct_lucro_saldo": sum(x["liquido_saldo"] > 0 for x in xs) / n,
            "pct_lucro_transfer": sum(x["liquido_transfer"] > 0 for x in xs) / n,
            "melhor": {k: melhor[k] for k in ("tempo", "compra", "venda", "bruto", "liquido_saldo", "liquido_transfer")},
            "par_mais_comum": max(pares, key=pares.get),
            "sim_saldo": simular("liquido_saldo"), "sim_transfer": simular("liquido_transfer"),
        })
    # série por dia: melhor lucro líquido (com saldo) entre as moedas e quantas amostras deram lucro
    dias = {}
    for x in linhas:
        d = x["tempo"][:10]
        a = dias.setdefault(d, {"dia": d, "amostras": 0, "com_lucro": 0, "melhor": -1.0})
        a["amostras"] += 1; a["com_lucro"] += x["liquido_saldo"] > limiar; a["melhor"] = max(a["melhor"], x["liquido_saldo"])
    lucro_saldo = sum(m.get("sim_saldo", {}).get("lucro_usd", 0) for m in moedas)
    lucro_transfer = sum(m.get("sim_transfer", {}).get("lucro_usd", 0) for m in moedas)
    agora = datetime.now(timezone.utc)
    terminou = agora >= fim
    if not linhas:
        veredito = "Ainda sem amostras."
    elif lucro_transfer > 0:
        veredito = "Deu lucro até transferindo a moeda a cada operação. Confira se as taxas do config.yaml são as suas antes de acreditar."
    elif lucro_saldo > 0:
        veredito = ("Só dá lucro mantendo saldo nas duas corretoras (dólar numa, moeda na outra). "
                    "Transferindo a cada operação, a taxa de saque come o ganho.")
    else:
        veredito = "Não compensa: depois das taxas, a diferença de preço entre as corretoras não paga a operação."
    return {
        "inicio": ini.strftime("%Y-%m-%dT%H:%M:%SZ"), "fim": fim.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "terminou": terminou, "atualizado": agora.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "amostras": len({x["tempo"] for x in linhas}), "valor_usd": usd, "limiar_lucro": limiar, "espera_min": espera,
        "taxa_taker": cfg["taxa_taker"], "corretoras": sorted(cfg["taxa_taker"]),
        "lucro_semana_saldo": round(lucro_saldo, 2), "lucro_semana_transfer": round(lucro_transfer, 2),
        "veredito": veredito,
        # taxa somada (compra + venda) que ainda empataria a operação em 5% das amostras: o "quanto precisaria pagar"
        "taxa_empate_p95": max((m.get("bruto_p95", 0) for m in moedas), default=0), "moedas": moedas, "dias": sorted(dias.values(), key=lambda a: a["dia"]),
        "falhas": falhas_total,
    }


def rodar(cfg_total: dict, dados: Path, resumo_so: bool = False):
    cfg = cfg_total["arbitragem"]
    dados.mkdir(parents=True, exist_ok=True)
    csv_path, res_path = dados / "arbitragem.csv", dados / "arbitragem_resumo.json"
    falhas = (json.loads(res_path.read_text()).get("falhas") if res_path.exists() else None) or {}
    ini, fim = janela(cfg)
    agora = datetime.now(timezone.utc)
    if not resumo_so and cfg.get("ativo") and ini <= agora < fim:
        s = requests.Session()
        ate = min(fim, agora + timedelta(minutes=float(cfg.get("duracao_min", 25))))
        while datetime.now(timezone.utc) < ate:
            t0 = time.time()
            linhas = amostrar(cfg, s, falhas)
            gravar(csv_path, linhas)
            print(datetime.now(timezone.utc).strftime("%H:%M:%S"),
                  " ".join(f'{x["moeda"]} {x["compra"]}→{x["venda"]} {x["liquido_saldo"]:+.3%}' for x in linhas))
            time.sleep(max(0, float(cfg.get("intervalo_seg", 60)) - (time.time() - t0)))
    elif not resumo_so:
        print("Fora da janela do teste (ou arbitragem.ativo: false): nada a coletar.")
    r = resumo(cfg, csv_path, falhas)
    res_path.write_text(json.dumps(r, ensure_ascii=False, indent=1))
    print(r["veredito"], f'(amostras: {r["amostras"]}, lucro simulado com saldo: US$ {r["lucro_semana_saldo"]}, '
          f'transferindo: US$ {r["lucro_semana_transfer"]})')
