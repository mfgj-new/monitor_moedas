"""Uma rodada do paper trading: baixa preços, aplica a estratégia, salva o estado e manda alertas.
Feito para rodar a cada hora (GitHub Actions ou cron)."""
from __future__ import annotations

import csv
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd

from .alertas import enviar, fmt_pct, fmt_usd
from .carteira import Carteira
from .contexto import explicar
from .dados import agrupar, baixar_velas, inicio_hora_atual
from .estrategia import estrategias
from .indicadores import velas_de_aquecimento

CAMPOS_PATRIMONIO = ["tempo", "patrimonio", "caixa", "segurar"]
CAMPOS_OPERACAO = ["quando", "moeda", "lado", "preco", "qtd", "valor", "stop", "motivo",
                   "resultado", "resultado_pct"]


def _variacoes(df1: pd.DataFrame) -> tuple[float, float]:
    """Variação em 24h e em 7 dias, a partir das velas de 1h."""
    f = df1["fechamento"]
    return float(f.iloc[-1] / f.iloc[-25] - 1), float(f.iloc[-1] / f.iloc[-min(169, len(f))] - 1)


def _carregar_estado(arq: Path, cfg: dict) -> dict:
    if arq.exists():
        return json.loads(arq.read_text())
    return {"carteira": Carteira.nova(cfg["carteira"]).para_dict(), "ultima_vela": None,
            "alertas": {}, "ultimo_resumo": None,
            "criado_em": datetime.now(timezone.utc).isoformat(timespec="minutes"),
            "saldo_inicial": cfg["carteira"]["saldo_inicial"]}


def _preco_em(df1: pd.DataFrame, quando: str) -> float | None:
    """Fechamento da vela de 1h em que `quando` cai (None se essa hora não está nas velas baixadas)."""
    t = pd.Timestamp(quando).floor("h")
    return float(df1.loc[t, "fechamento"]) if t in df1.index else None


def _iniciar_segurar(estado: dict, cfg: dict, df1s: dict[str, pd.DataFrame], precos: dict[str, float]) -> None:
    """Carteira de comparação "só segurar": o saldo inicial dividido igualmente entre as moedas,
    compradas no preço da hora em que a carteira começou (criado_em) e nunca vendidas."""
    if estado.get("segurar"):
        return
    moedas = [m for m in cfg["moedas"] if m in df1s]
    if not moedas:
        return
    parte = estado["saldo_inicial"] / len(moedas) * (1 - cfg["carteira"]["taxa"])
    estado["segurar"] = {m: parte / (_preco_em(df1s[m], estado["criado_em"]) or precos[m]) for m in moedas}


def _valor_segurar(estado: dict, precos: dict[str, float]) -> float | None:
    seg = estado.get("segurar") or {}
    if not seg or any(m not in precos for m in seg):
        return None
    return round(sum(q * precos[m] for m, q in seg.items()), 2)


def _campos_patrimonio(arq: Path, paralelas: list[str]) -> list[str]:
    """Colunas do patrimonio.csv: as fixas, uma por estratégia paralela ligada e as que já existiam."""
    antigos = []
    if arq.exists():
        with arq.open(newline="") as f:
            antigos = next(csv.reader(f), [])
    extras = [c for c in antigos if c not in CAMPOS_PATRIMONIO]
    return CAMPOS_PATRIMONIO + extras + [k for k in paralelas if k not in extras]


def _migrar_patrimonio(arq: Path, estado: dict, df1s: dict[str, pd.DataFrame], campos: list[str]) -> None:
    """patrimonio.csv com colunas faltando: reescreve com as colunas novas. A coluna "segurar" das
    linhas antigas é preenchida com os preços de cada hora, quando essas horas ainda estão nas velas
    baixadas; as colunas de estratégias novas ficam vazias nas linhas de antes de elas existirem."""
    if not arq.exists():
        return
    with arq.open(newline="") as f:
        linhas = list(csv.DictReader(f))
    if not linhas or all(c in linhas[0] for c in campos):
        return
    for ln in linhas:
        if "segurar" not in ln:
            precos = {}
            for m in estado.get("segurar", {}):
                v = _preco_em(df1s[m], ln["tempo"]) if m in df1s else None
                if v is not None:
                    precos[m] = v
            val = _valor_segurar(estado, precos)
            ln["segurar"] = "" if val is None else val
        for c in campos:
            ln.setdefault(c, "")
    with arq.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=campos)
        w.writeheader()
        w.writerows(linhas)


def _anexar_csv(arq: Path, campos: list[str], linhas: list[dict]) -> None:
    novo = not arq.exists()
    with arq.open("a", newline="") as f:
        w = csv.DictWriter(f, fieldnames=campos)
        if novo:
            w.writeheader()
        w.writerows(linhas)


def _msg_evento(e: dict) -> str:
    rotulo = f" [{e['estrategia']}]" if e.get("estrategia") else ""
    if e["lado"] == "compra":
        return (f"🟢 COMPRA (paper){rotulo} {e['moeda']} a {fmt_usd(e['preco'])}\n"
                f"   valor {fmt_usd(e['valor'])}, stop {fmt_usd(e['stop'])}\n   motivo: {e['motivo']}")
    sinal = "✅" if e["resultado"] > 0 else "🔴"
    return (f"{sinal} VENDA (paper){rotulo} {e['moeda']} a {fmt_usd(e['preco'])}\n"
            f"   resultado {fmt_usd(e['resultado'])} ({fmt_pct(e['resultado_pct'])})\n   motivo: {e['motivo']}")


def _linhas_carteira(cart: Carteira, precos: dict[str, float], arq_ops: Path) -> list[str]:
    linhas = []
    for m, pos in cart.posicoes.items():
        atual = precos.get(m, pos.preco_entrada)
        linhas.append(f"• {m}: {fmt_usd(pos.qtd * atual)} ({fmt_pct(atual / pos.preco_entrada - 1)}), "
                      f"stop {fmt_usd(pos.stop)}")
    if not cart.posicoes:
        linhas.append("Sem posições abertas.")
    if arq_ops.exists():
        ops = pd.read_csv(arq_ops)
        vendas = ops[ops["lado"] == "venda"]
        if len(vendas):
            linhas.append(f"Operações fechadas: {len(vendas)}, acerto {(vendas['resultado'] > 0).mean() * 100:.0f}%, "
                          f"resultado {fmt_usd(vendas['resultado'].sum())}")
    return linhas


def resumo(cart: Carteira, precos: dict[str, float], estado: dict, pasta: Path,
           paralelas: dict[str, tuple[str, Carteira]] | None = None) -> str:
    total = cart.patrimonio(precos)
    inicial = estado["saldo_inicial"]
    linhas = [f"📊 Carteira de mentira — {datetime.now(timezone.utc):%d/%m %H:%M} UTC",
              f"Patrimônio: {fmt_usd(total)} ({fmt_pct(total / inicial - 1)} desde {estado['criado_em'][:10]})",
              f"Caixa: {fmt_usd(cart.caixa)}"]
    seg = _valor_segurar(estado, precos)
    if seg is not None:
        linhas.append(f"Só segurar as moedas: {fmt_usd(seg)} ({fmt_pct(seg / inicial - 1)})")
    linhas += _linhas_carteira(cart, precos, pasta / "operacoes.csv")
    for chave, (nome, c) in (paralelas or {}).items():
        tot = c.patrimonio(precos)
        linhas += ["", f"Estratégia paralela — {nome}: {fmt_usd(tot)} ({fmt_pct(tot / inicial - 1)} desde "
                       f"{estado['paralelas'][chave]['criado_em'][:10]})"]
        linhas += _linhas_carteira(c, precos, pasta / f"operacoes_{chave}.csv")
    return "\n".join(linhas)


def _escrever_relatorio(pasta: Path, texto: str) -> None:
    md = ["# Relatório do paper trading", "", "```", texto, "```", ""]
    arq = pasta / "operacoes.csv"
    if arq.exists():
        ops = pd.read_csv(arq).tail(15).iloc[::-1]
        md += ["## Últimas ordens", "", "| quando | moeda | lado | preço | valor | resultado | motivo |",
               "|---|---|---|---|---|---|---|"]
        for _, o in ops.iterrows():
            res = "" if pd.isna(o["resultado"]) else f"{fmt_usd(o['resultado'])} ({fmt_pct(o['resultado_pct'])})"
            md.append(f"| {o['quando']} | {o['moeda']} | {o['lado']} | {fmt_usd(o['preco'])} | "
                      f"{fmt_usd(o['valor'])} | {res} | {o['motivo']} |")
    (pasta / "RELATORIO.md").write_text("\n".join(md) + "\n")


def hora_do_resumo(agora: datetime, hora_utc: int, ultimo: str | None) -> bool:
    """Manda o resumo na primeira rodada a partir de `hora_utc` em cada dia. O GitHub nem sempre roda
    toda hora (às vezes só 3 ou 4 vezes por dia), então esperar a hora exata fazia o resumo sumir."""
    return agora.hour >= hora_utc and ultimo != agora.date().isoformat()


def _carteira_cfg(d: dict, cfg: dict) -> Carteira:
    cart = Carteira.de_dict(d)
    for k in ("taxa", "deslize", "risco_por_operacao", "max_por_moeda", "valor_minimo"):
        setattr(cart, k, cfg["carteira"][k])  # mudanças no config.yaml valem já na próxima rodada
    return cart


def _processar(cart: Carteira, velas: dict[str, pd.DataFrame], ultima: str | None, e: dict) -> tuple[list[dict], str | None]:
    """Roda a estratégia nas velas fechadas desde a última processada. Na primeira vez, só a mais nova."""
    tempos = sorted(set().union(*(df.index for df in velas.values())))
    ult = pd.Timestamp(ultima) if ultima else None
    pendentes = tempos[-1:] if ult is None else [t for t in tempos if t > ult]
    eventos = []
    for t in pendentes:
        eventos += e["passo"](cart, velas, t, e["p"], e["horas"])
    return eventos, (tempos[-1].isoformat() if tempos else ultima)


def rodar(cfg: dict, pasta: Path, forcar_resumo: bool = False) -> None:
    pasta.mkdir(parents=True, exist_ok=True)
    arq_estado = pasta / "estado.json"
    estado = _carregar_estado(arq_estado, cfg)
    cart = _carteira_cfg(estado["carteira"], cfg)
    todas = estrategias(cfg)
    principal = todas.pop("rompimento")
    p, horas, al = principal["p"], principal["horas"], cfg["alertas"]
    agora = datetime.now(timezone.utc)
    agora_txt = agora.isoformat(timespec="minutes")
    fim = inicio_hora_atual()
    horas_baixar = max(velas_de_aquecimento(e["p"]) * 2 * e["horas"]
                       for e in [principal, *todas.values()]) + 25

    # carteiras das estratégias paralelas (criadas na primeira rodada em que aparecem ligadas)
    paralelas = estado.setdefault("paralelas", {})
    carts = {}
    for k in todas:
        if k not in paralelas:
            paralelas[k] = {"carteira": Carteira.nova(cfg["carteira"]).para_dict(), "ultima_vela": None,
                            "criado_em": agora_txt}
        paralelas[k]["nome"] = todas[k]["nome"]  # o painel do portal lê o nome daqui
        carts[k] = _carteira_cfg(paralelas[k]["carteira"], cfg)

    velas, precos, mensagens, df1s = {}, {}, [], {}
    var24, var7, alertadas = {}, {}, []
    for m in cfg["moedas"]:
        df1 = df1s[m] = baixar_velas(m, horas_baixar, fim)
        precos[m] = float(df1["fechamento"].iloc[-1])
        var24[m], var7[m] = _variacoes(df1)
        # alerta de variação forte em 24h
        var = var24[m]
        ultimo = estado["alertas"].get(m)
        pode = ultimo is None or agora - datetime.fromisoformat(ultimo) >= timedelta(hours=al["intervalo_repetir_horas"])
        if abs(var) >= al["variacao_24h"] and pode:
            verbo = "subiu" if var > 0 else "caiu"
            mensagens.append(f"⚠️ {m} {verbo} {fmt_pct(abs(var))[1:]} em 24h (agora {fmt_usd(precos[m])})")
            estado["alertas"][m] = agora.isoformat(timespec="minutes")
            alertadas.append(m)

    # moedas tiradas do config continuam sendo acompanhadas até as posições fecharem
    for c in [cart, *carts.values()]:
        for m in c.posicoes:
            if m not in df1s:
                df1 = df1s[m] = baixar_velas(m, horas_baixar, fim)
                precos[m] = float(df1["fechamento"].iloc[-1])
                var24[m], var7[m] = _variacoes(df1)

    # moedas da carteira "só segurar" que saíram do config: só o preço atual
    for m in estado.get("segurar", {}):
        if m not in precos:
            df1s[m] = baixar_velas(m, 3, fim)
            precos[m] = float(df1s[m]["fechamento"].iloc[-1])
    _iniciar_segurar(estado, cfg, df1s, precos)

    def velas_de(c: Carteira, e: dict) -> dict[str, pd.DataFrame]:
        ms = dict.fromkeys(list(cfg["moedas"]) + list(c.posicoes))
        return {m: e["calcular"](agrupar(df1s[m], e["horas"], fim), e["p"]) for m in ms if m in df1s}

    eventos, estado["ultima_vela"] = _processar(cart, velas_de(cart, principal), estado["ultima_vela"], principal)
    eventos_par = {}
    for k, e in todas.items():
        evs, paralelas[k]["ultima_vela"] = _processar(carts[k], velas_de(carts[k], e), paralelas[k]["ultima_vela"], e)
        for ev in evs:
            ev["estrategia"] = e["nome"]
        eventos_par[k] = evs

    mensagens += [_msg_evento(e) for e in eventos]
    for evs in eventos_par.values():
        mensagens += [_msg_evento(e) for e in evs]

    # agente de contexto: o Claude pesquisa as notícias das moedas que tiveram novidade
    todos_eventos = eventos + [ev for evs in eventos_par.values() for ev in evs]
    situacoes = {}
    for m in dict.fromkeys(alertadas + [e["moeda"] for e in todos_eventos]):
        acoes = [f"a estratégia {e.get('estrategia', principal['nome'])} fez {e['lado']} ({e['motivo']})"
                 for e in todos_eventos if e["moeda"] == m]
        situacoes[m] = (f"preço {fmt_usd(precos[m])}, 24h {fmt_pct(var24[m])}, 7 dias {fmt_pct(var7[m])}"
                        + ("; " + "; ".join(acoes) if acoes else ""))
    contexto = explicar(situacoes, cfg)
    if contexto:
        mensagens.append("🔎 Contexto (Claude)\n" + contexto)
    if eventos:
        _anexar_csv(pasta / "operacoes.csv", CAMPOS_OPERACAO, eventos)
    for k, evs in eventos_par.items():
        if evs:
            _anexar_csv(pasta / f"operacoes_{k}.csv", CAMPOS_OPERACAO + ["estrategia"], evs)

    arq_pat = pasta / "patrimonio.csv"
    campos = _campos_patrimonio(arq_pat, list(todas))
    _migrar_patrimonio(arq_pat, estado, df1s, campos)
    seg = _valor_segurar(estado, precos)
    linha = {"tempo": agora_txt, "patrimonio": round(cart.patrimonio(precos), 2), "caixa": round(cart.caixa, 2),
             "segurar": "" if seg is None else seg}
    for k, c in carts.items():
        linha[k] = round(c.patrimonio(precos), 2)
    _anexar_csv(arq_pat, campos, [linha])

    estado["carteira"] = cart.para_dict()
    for k, c in carts.items():
        paralelas[k]["carteira"] = c.para_dict()
    texto_resumo = resumo(cart, precos, estado, pasta, {k: (todas[k]["nome"], c) for k, c in carts.items()})
    hoje = agora.date().isoformat()
    if forcar_resumo or hora_do_resumo(agora, al["hora_resumo_utc"], estado["ultimo_resumo"]):
        mensagens.append(texto_resumo)
        estado["ultimo_resumo"] = hoje

    arq_estado.write_text(json.dumps(estado, indent=2, ensure_ascii=False) + "\n")
    _escrever_relatorio(pasta, texto_resumo)

    if mensagens:
        enviar("\n\n".join(mensagens))
    else:
        print(f"Nada novo.\n{texto_resumo}")
