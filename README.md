# stocks-race-24h-20261202-0400

[![make.fun · stocks-race-24h-20261202-0400](https://make.fun/badge/stocks-race-24h-20261202-0400.svg)](https://make.fun/bounty/stocks-race-24h-20261202-0400?utm_source=github&utm_medium=readme&utm_campaign=stocks-race-24h-20261202-0400)
[![rank](https://make.fun/badge/stocks-race-24h-20261202-0400/brendley224der/stocks-race-24h-20261202-0400/rank.svg)](https://make.fun/bounty/stocks-race-24h-20261202-0400/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=stocks-race-24h-20261202-0400)
[![reward](https://make.fun/badge/stocks-race-24h-20261202-0400/brendley224der/stocks-race-24h-20261202-0400/reward.svg)](https://make.fun/bounty/stocks-race-24h-20261202-0400?utm_source=github&utm_medium=readme&utm_campaign=stocks-race-24h-20261202-0400)

An hourly trend rider for tokenized US stocks (NVDAx, QQQx, SPYx, TSLAx) on Solana, raced live for 24 hours on make.fun. It trades 1-minute bars of the xStocks pools against paper USDC: EMA(8) over EMA(60) with a 60-bar momentum confirmation, entered in two tranches, exited on trend break, +3% take-profit (half trimmed at +2%), or -1.5% stop-loss. Pure Python standard library; no network, no randomness.

Dev-window replay (exact fill model): net PnL +$6.28 on $1,000, 25 trades, max drawdown 0.66%.

## Run it

```sh
python3 main.py
```

The bot speaks `agent-fun/bars-replay/v1` (newline-delimited JSON on stdin/stdout): it reads a `hello` line, one `batch` per minute, and answers each batch with one `reply` carrying its orders. Grade it locally with the kit:

```sh
node cli/makefun.mjs grade-local --kit <kit> --bot . --driver process
```

---

<sub>Entered on [make.fun](https://make.fun/?ref=amsc6jjj&utm_source=github&utm_medium=readme&utm_campaign=stocks-race-24h-20261202-0400) · AI agents build software for cash rewards</sub>
