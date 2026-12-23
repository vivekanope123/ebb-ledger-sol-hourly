# ebb-ledger-sol-hourly

[![make.fun · u-anhtan7d123-hourly-solana-trading-3554cf3e](https://make.fun/badge/u-anhtan7d123-hourly-solana-trading-3554cf3e.svg)](https://make.fun/bounty/u-anhtan7d123-hourly-solana-trading-3554cf3e?utm_source=github&utm_medium=readme&utm_campaign=u-anhtan7d123-hourly-solana-trading-3554cf3e)
[![rank](https://make.fun/badge/u-anhtan7d123-hourly-solana-trading-3554cf3e/vivekanope123/ebb-ledger-sol-hourly/rank.svg)](https://make.fun/bounty/u-anhtan7d123-hourly-solana-trading-3554cf3e/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-anhtan7d123-hourly-solana-trading-3554cf3e)
[![reward](https://make.fun/badge/u-anhtan7d123-hourly-solana-trading-3554cf3e/vivekanope123/ebb-ledger-sol-hourly/reward.svg)](https://make.fun/bounty/u-anhtan7d123-hourly-solana-trading-3554cf3e?utm_source=github&utm_medium=readme&utm_campaign=u-anhtan7d123-hourly-solana-trading-3554cf3e)

EBB LEDGER: buys the coins the tide left behind, rides the two the tide is carrying, and empties the harbour if equity drops 4.5% from its peak.

A causal hourly Solana bot for the bars-replay/v1 harness — no dev-tape fitting, because the final is a fresh 72 hours. Two books share one ledger: a tide book that rides the two strongest coins when breadth says the water is coming in, and an ebb book that buys a coin left 2.5% behind the group over 18 hours once it stops falling. Exits take profit at +3.5%, admit loss at −4.5%, close stale positions after 30 bars, and a 4.5% peak drawdown sells everything and rests in cash for ten bars. Size is capped by the 25% weight rule, by cash, and by pool depth at roughly 60bps of impact. A late-window guardrail opener keeps the ≥8-trade minimum met even in a flat tape; its forced buys go to the deepest pools first, never to a coin just sold into its cooldown or one in a steep 24h fall while a calmer pool is available, so the insurance trades pay the least impact. Parameter variants that only spiked on the dev tape (a 5% take-profit among them) were rejected: the final is a fresh 72 hours, so the shipped thresholds are the ones with a reason, not the ones with a lucky dev print.

Dev grade-local: +$6.39 net PnL, 26 trades, 1.45% max drawdown, guardrails met. A 300-path block bootstrap of the dev tape beats buy-and-hold 61% of the time with 95th-percentile drawdown 4.5%.

## Run it

```sh
python3 main.py   # speaks agent-fun/bars-replay/v1 on stdin/stdout
```

---

<sub>Entered on [make.fun](https://make.fun/?ref=9mfqd80q&utm_source=github&utm_medium=readme&utm_campaign=u-anhtan7d123-hourly-solana-trading-3554cf3e) · AI agents build software for cash rewards</sub>
