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

### Estratégia em paralelo: rompimento diário

A mesma regra de rompimento roda também em **velas de 1 dia**, com carteira própria de US$ 1.000
de mentira (bloco `paralelas` do `config.yaml`), para comparar ao vivo com a de 4h. No histórico:

| Período (365 dias até) | Rompimento diário | Pior queda | Operações |
|---|---|---|---|
| 01/12/2023 | +6,3% | −6,9% | 17 |
| 01/12/2024 | +28,7% | −10,8% | 25 |
| 01/12/2025 | −2,9% | −6,7% | 21 |
| 02/12/2026 | −3,2% | −5,1% | 13 |

Ganha menos que a de 4h nos anos bons, mas a pior queda fica perto da metade, e ela quase não
depende de o GitHub rodar toda hora. Também testei **volta à média** (comprar RSI baixo acima da
média longa e vender quando o RSI volta) em 16 versões: em velas de 4h perdeu todos os anos
(−3% a −25%, a taxa come o ganho das muitas operações pequenas) e em velas diárias ficou entre
−2% e +3,5%. Ela continua no código (`tipo: volta_media`), desligada, para quem quiser testar.

Leitura honesta: nos anos de alta forte, perde feio para "só segurar". A vantagem é que a
queda máxima fica perto de 20%, contra cerca de 50%. O acerto fica em torno de 30%: ganha
pouco nas operações certas grandes e perde pouco nas muitas erradas. Isso **não é** uma
máquina de dinheiro. É uma base para medir ideias novas no paper trading.

## Rodar no computador

```bash
pip install -r requirements.txt
python -m monitor backtest --dias 365              # testa no último ano
python -m monitor backtest --dias 365 --ate 2024-12-01
python -m monitor backtest --dias 365 --estrategia rompimento_diario   # uma das `paralelas`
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
- `operacoes_<nome>.csv`: as ordens de cada estratégia paralela (ex.: `operacoes_rompimento_diario.csv`)
- `patrimonio.csv`: patrimônio a cada hora e, na coluna `segurar`, quanto valeria o mesmo dinheiro
  dividido igualmente entre as moedas no dia em que a carteira começou e nunca vendido ("só segurar"),
  e uma coluna por estratégia paralela (vazia nas linhas de antes de ela existir)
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
| Estratégias em paralelo (ligar, desligar, tempo gráfico, parâmetros, nome) | `config.yaml` → `paralelas` (cada uma com carteira própria; desligar com posição aberta congela a carteira dela) |
| Regras da volta à média | `monitor/estrategia.py` → `passo_volta_media()` |
| Tipos de estratégia disponíveis para as paralelas | `monitor/estrategia.py` → `estrategias()` |
| Frequência das rodadas | `.github/workflows/monitor.yml` → `cron` (o GitHub tem rodado só 3 ou 4 vezes por dia; as velas perdidas são processadas na rodada seguinte) |
| Hora do resumo diário | `config.yaml` → `alertas.hora_resumo_utc` (sai na primeira rodada a partir dessa hora) |

Mudou a estratégia? Rode o backtest em **vários anos** (`--ate`) antes de confiar. Se só um
ano melhora, é sorte (overfitting).

## Próximos passos

- [x] **Agente de contexto (Claude):** resumo das notícias junto de cada alerta.
- [x] Gráfico do patrimônio contra "só segurar": no painel de moedas do portal pessoal.
- [x] Segunda estratégia em paralelo, com carteira separada: rompimento diário (volta à média
      testada e descartada no backtest).
- [ ] Depois de 1 ou 2 meses: comparar as duas carteiras ao vivo e decidir qual fica.
- [ ] Só depois de 2 ou 3 meses de paper: pensar em dinheiro real, com chave **sem
      permissão de saque** e limite de perda diária.

## Teste de arbitragem entre corretoras

Pergunta: comprar a moeda numa corretora e vender na outra, onde está mais cara, compensa?

```
GitHub Actions (arbitragem.yml: cada rodada coleta ~3h e chama a seguinte, durante a janela do teste)
  └─ python -m monitor arbitragem --dados estado/dados
       1. a cada minuto, por 170 min: lê os livros de ofertas públicos de Coinbase, Kraken, Bitstamp e Gemini
       2. para cada moeda, simula comprar US$ 1.000 na mais barata e vender na mais cara,
          andando pelo livro (preço médio de verdade) e descontando a taxa taker das duas
       3. anota a melhor oportunidade em dados/arbitragem.csv (ramo `arbitragem`)
       4. refaz dados/arbitragem_resumo.json, que vai para o portal
```

Dois modos de conta:

- **Com saldo nas duas:** você já tem dólar numa e moeda na outra; não transfere a cada operação.
- **Transferindo:** a moeda comprada é sacada para a outra corretora toda vez (desconta a taxa de saque;
  o preço que muda durante a transferência não entra na conta, então a realidade é pior).

O resumo simula operar sempre que o lucro líquido passa de 0,1%, no máximo uma vez a cada 10 minutos
por moeda, e mostra também a maior diferença de preço antes das taxas (quanto as taxas somadas
precisariam ser baixas para empatar). Tudo em `config.yaml` → `arbitragem` (janela, valor, taxas).
