# Monitor de moedas (paper trading)

Agente que acompanha BTC, ETH, SOL e XRP, aplica uma estratégia de regras fixas e opera
**com dinheiro de mentira**. Manda alertas no Telegram: compras, vendas, variações fortes
em 24h e um resumo diário da carteira.

Ele não usa chave de corretora e não tem como mexer em dinheiro de verdade. Só lê a API
pública de cotações da Coinbase.

## Como funciona

```
GitHub Actions (de hora em hora)
  └─ python -m monitor rodar
       1. baixa as velas de 1h de cada moeda (Coinbase, API pública)
       2. junta em velas de 4h e calcula EMA, RSI, ATR e canais
       3. para cada vela de 4h nova: checa stops e saídas, depois entradas
       4. salva carteira e ordens no ramo `paper` (pasta dados/)
       5. se houve compra, venda ou alerta: o agente de contexto (Claude) pesquisa as notícias
       6. manda as novidades no Telegram
```

**Estratégia "rompimento com tendência":**

- **Compra** quando o fechamento passa da máxima das últimas 20 velas, o preço está acima
  da EMA 100 e o RSI está abaixo de 80.
- **Tamanho da posição:** se o stop for atingido, perde-se cerca de 1% do patrimônio.
  Cada moeda tem teto de 25% do patrimônio.
- **Vende** no stop móvel (preço − 3 × ATR, que só sobe) ou quando fecha abaixo da mínima
  das últimas 10 velas.

O backtest (`monitor/backtest.py`) usa exatamente as mesmas funções do modo ao vivo.

### Resultado no histórico (velas de 4h, taxa de 0,1%, US$ 1.000 de mentira)

| Período (365 dias até) | Estratégia | Pior queda | Só segurar | Pior queda |
|---|---|---|---|---|
| 01/12/2023 | +33,7% | −14,0% | +150,5% | −33,5% |
| 01/12/2024 | +43,2% | −20,5% | +182,8% | −36,2% |
| 01/12/2025 | +7,7% | −16,5% | −13,9% | −49,5% |
| 02/12/2026 | −17,4% | −19,1% | −45,6% | −52,2% |

Leitura honesta: nos anos de alta forte, perde feio para "só segurar". A vantagem é que a
queda máxima fica perto de 20%, contra cerca de 50%. O acerto fica em torno de 30%: ganha
pouco nas operações certas grandes e perde pouco nas muitas erradas. Isso **não é** uma
máquina de dinheiro. É uma base para medir ideias novas no paper trading.

## Rodar no computador

```bash
pip install -r requirements.txt
python -m monitor backtest --dias 365              # testa no último ano
python -m monitor backtest --dias 365 --ate 2024-12-01
python -m monitor rodar --resumo                   # uma rodada do paper trading (estado em dados/)
python -m pytest                                    # testes (sem internet)
```

## Alertas no Telegram

1. No Telegram, fale com **@BotFather**, mande `/newbot` e guarde o token.
2. Mande qualquer mensagem para o seu bot novo.
3. Abra `https://api.telegram.org/bot<TOKEN>/getUpdates` e copie o número em `"chat":{"id": ...}`.
4. No GitHub: **Settings → Secrets and variables → Actions → New repository secret**.
   Crie `TELEGRAM_TOKEN` e `TELEGRAM_CHAT_ID`.
5. Na aba **Actions → Monitor de moedas → Run workflow**, marque "Mandar o resumo" e rode.

Sem os segredos, o monitor roda do mesmo jeito e as mensagens aparecem só no log do Actions.

## Agente de contexto (Claude)

Quando sai uma compra, uma venda ou um alerta de variação, o monitor manda para o Claude as moedas
envolvidas, com preço e variação de 24h e 7 dias. O Claude pesquisa na web (até 5 buscas) as
notícias das últimas 72h e devolve 2 ou 3 frases por moeda com o motivo provável e a fonte, mais
uma linha "De olho:". O resumo vai junto na mesma mensagem do Telegram:

```
⚠️ SOL-USD caiu 9,4% em 24h (agora $118,20)

🔎 Contexto (Claude)
SOL-USD: ... (CoinDesk)
De olho: ...
```

O agente **só explica**: não decide nada. Quem compra e vende continua sendo a regra fixa.

**Para ligar:**

1. Crie uma chave em https://platform.claude.com, no menu API keys. A cobrança é separada da
   assinatura do claude.ai e é pré-paga: coloque um pouco de crédito, por exemplo US$ 5.
2. No GitHub, crie o segredo `ANTHROPIC_API_KEY` com ela, no mesmo lugar dos segredos do Telegram.
3. Para testar no computador: `ANTHROPIC_API_KEY=... python -m monitor contexto SOL-USD BTC-USD`

**Custo:** só roda quando há novidade, que costuma ser poucas vezes por semana. Cada chamada fica
em torno de US$ 0,10 a 0,30 (buscas mais o texto das páginas lidas), ou seja, poucos dólares por
mês. Para gastar menos, troque `contexto.modelo` para `claude-sonnet-5-5` ou baixe
`contexto.max_buscas`.

Se a chave faltar ou a API falhar, o monitor segue normal, só sem o resumo.

## Onde ver os resultados

No ramo **`paper`** do repositório, pasta `dados/`:

- `RELATORIO.md`: carteira atual e últimas ordens, legível direto no GitHub
- `operacoes.csv`: todas as compras e vendas, com motivo e resultado
- `patrimonio.csv`: patrimônio a cada hora e, na coluna `segurar`, quanto valeria o mesmo dinheiro
  dividido igualmente entre as moedas no dia em que a carteira começou e nunca vendido ("só segurar")
- `estado.json`: estado interno (caixa, posições, stops)

Para **zerar a carteira** e começar de novo, apague o ramo `paper`. Ele é recriado na
próxima rodada.

## Onde alterar

| O que | Onde |
|---|---|
| Moedas acompanhadas | `config.yaml` → `moedas` (pares da Coinbase em USD) |
| Tamanho da vela (1h, 4h, 1 dia...) | `config.yaml` → `tempo_grafico_horas` |
| Saldo inicial, taxa, deslize, risco por operação, teto por moeda | `config.yaml` → `carteira` |
| Parâmetros da estratégia (canais, EMA, RSI, stop) | `config.yaml` → `estrategia` |
| Alerta de variação em 24h e hora do resumo diário | `config.yaml` → `alertas` |
| Regras de compra e venda (lógica) | `monitor/estrategia.py` → `passo()` |
| Indicadores novos | `monitor/indicadores.py` → `calcular()` |
| Texto das mensagens | `monitor/ao_vivo.py` (`_msg_evento`, `resumo`) |
| Fonte das cotações | `monitor/dados.py` |
| Ligar/desligar o agente de contexto, modelo, esforço, número de buscas | `config.yaml` → `contexto` |
| O que o agente de contexto escreve (instruções) | `monitor/contexto.py` → `INSTRUCOES` |
| Quando o agente é chamado e o que ele recebe | `monitor/ao_vivo.py` → bloco "agente de contexto" |
| Carteira de comparação "só segurar" (moedas e divisão) | `monitor/ao_vivo.py` → `_iniciar_segurar()` (usa as `moedas` do config na criação; para refazer, apague `segurar` do `estado.json`) |
| Frequência das rodadas | `.github/workflows/monitor.yml` → `cron` |

Mudou a estratégia? Rode o backtest em **vários anos** (`--ate`) antes de confiar. Se só um
ano melhora, é sorte (overfitting).

## Próximos passos

- [x] **Agente de contexto (Claude):** resumo das notícias junto de cada alerta.
- [x] Gráfico do patrimônio contra "só segurar": no painel de moedas do portal pessoal.
- [ ] Testar uma segunda estratégia em paralelo, com carteira separada, para comparar.
- [ ] Só depois de 2 ou 3 meses de paper: pensar em dinheiro real, com chave **sem
      permissão de saque** e limite de perda diária.
