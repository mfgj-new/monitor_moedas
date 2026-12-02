"""Carteira de mentira (paper trading): caixa, posições e histórico de ordens."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field


@dataclass
class Posicao:
    qtd: float
    preco_entrada: float
    stop: float
    entrada_em: str
    custo: float  # dólares gastos, já com taxa


@dataclass
class Carteira:
    caixa: float
    taxa: float
    deslize: float
    risco_por_operacao: float
    max_por_moeda: float
    valor_minimo: float
    posicoes: dict[str, Posicao] = field(default_factory=dict)

    @classmethod
    def nova(cls, cfg: dict) -> "Carteira":
        return cls(caixa=cfg["saldo_inicial"], **{k: cfg[k] for k in
                   ("taxa", "deslize", "risco_por_operacao", "max_por_moeda", "valor_minimo")})

    # ---- valores ----
    def patrimonio(self, precos: dict[str, float]) -> float:
        return self.caixa + sum(p.qtd * precos.get(m, p.preco_entrada) for m, p in self.posicoes.items())

    # ---- ordens ----
    def comprar(self, moeda: str, preco: float, stop: float, quando: str, motivo: str,
                precos: dict[str, float]) -> dict | None:
        if moeda in self.posicoes or stop >= preco:
            return None
        preco_exec = preco * (1 + self.deslize)
        total = self.patrimonio(precos)
        qtd = (total * self.risco_por_operacao) / (preco_exec - stop)  # perde ~risco% se bater no stop
        qtd = min(qtd, total * self.max_por_moeda / preco_exec)
        qtd = min(qtd, self.caixa / (preco_exec * (1 + self.taxa)))
        if qtd * preco_exec < self.valor_minimo:
            return None
        custo = qtd * preco_exec * (1 + self.taxa)
        self.caixa -= custo
        self.posicoes[moeda] = Posicao(qtd, preco_exec, stop, quando, custo)
        return {"quando": quando, "moeda": moeda, "lado": "compra", "preco": preco_exec, "qtd": qtd,
                "valor": custo, "stop": stop, "motivo": motivo, "resultado": None, "resultado_pct": None}

    def vender(self, moeda: str, preco: float, quando: str, motivo: str) -> dict | None:
        pos = self.posicoes.pop(moeda, None)
        if pos is None:
            return None
        preco_exec = preco * (1 - self.deslize)
        recebido = pos.qtd * preco_exec * (1 - self.taxa)
        self.caixa += recebido
        resultado = recebido - pos.custo
        return {"quando": quando, "moeda": moeda, "lado": "venda", "preco": preco_exec, "qtd": pos.qtd,
                "valor": recebido, "stop": pos.stop, "motivo": motivo, "resultado": resultado,
                "resultado_pct": resultado / pos.custo}

    # ---- salvar / carregar ----
    def para_dict(self) -> dict:
        d = asdict(self)
        d["posicoes"] = {m: asdict(p) for m, p in self.posicoes.items()}
        return d

    @classmethod
    def de_dict(cls, d: dict) -> "Carteira":
        d = dict(d)
        posicoes = {m: Posicao(**p) for m, p in d.pop("posicoes", {}).items()}
        return cls(posicoes=posicoes, **d)
