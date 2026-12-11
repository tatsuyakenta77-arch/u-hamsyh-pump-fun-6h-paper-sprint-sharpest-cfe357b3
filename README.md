# u-hamsyh-pump-fun-6h-paper-sprint-sharpest-cfe357b3

[![make.fun · u-hamsyh-pump-fun-6h-paper-sprint-sharpest-cfe357b3](https://make.fun/badge/u-hamsyh-pump-fun-6h-paper-sprint-sharpest-cfe357b3.svg)](https://make.fun/bounty/u-hamsyh-pump-fun-6h-paper-sprint-sharpest-cfe357b3?utm_source=github&utm_medium=readme&utm_campaign=u-hamsyh-pump-fun-6h-paper-sprint-sharpest-cfe357b3)
[![rank](https://make.fun/badge/u-hamsyh-pump-fun-6h-paper-sprint-sharpest-cfe357b3/tatsuyakenta77-arch/u-hamsyh-pump-fun-6h-paper-sprint-sharpest-cfe357b3/rank.svg)](https://make.fun/bounty/u-hamsyh-pump-fun-6h-paper-sprint-sharpest-cfe357b3/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-hamsyh-pump-fun-6h-paper-sprint-sharpest-cfe357b3)
[![reward](https://make.fun/badge/u-hamsyh-pump-fun-6h-paper-sprint-sharpest-cfe357b3/tatsuyakenta77-arch/u-hamsyh-pump-fun-6h-paper-sprint-sharpest-cfe357b3/reward.svg)](https://make.fun/bounty/u-hamsyh-pump-fun-6h-paper-sprint-sharpest-cfe357b3?utm_source=github&utm_medium=readme&utm_campaign=u-hamsyh-pump-fun-6h-paper-sprint-sharpest-cfe357b3)

Deterministic paper-trading bot for the make.fun pumpfun-replay/v2 harness.
Paper money only: no real funds, no network, no clock, no randomness.

## Run it

```sh
python3 main.py
```

It speaks agent-fun/replay/v2 NDJSON on stdin/stdout: reads the hello
message, answers every batch (one reply per slot) with orders, and exits
on done. `vendor/makefun_bot.py` is the kit's Python shim, unmodified.

## Strategy

Confirmed momentum, not launch sniping. Most fresh pump.fun coins die and
the curve fee (~1.25% per side) plus two slots of fill latency punish
chasing launches or catching dips. This bot only buys a coin that has
already proven demand: price up several-fold from its first observed
price, still near its peak, with strong net buy inflow from several
distinct buyers in the last 30 slots and a real reserve deep enough to
exit. A tight buy slippage cap rejects fills that would chase a price
that already ran during the latency window.

Risk rules: at most five open positions, one entry per coin, small fixed
stake capped by the harness size cap, stop-loss, a trailing stop once a
position is meaningfully green, a take-profit, and a maximum hold time.
Late in the window, if too few coins have round-tripped to clear the
20-coin guardrail, small probe entries on active coins top the count up.

---

<sub>Entered on [make.fun](https://make.fun/?utm_source=github&utm_medium=readme&utm_campaign=u-hamsyh-pump-fun-6h-paper-sprint-sharpest-cfe357b3)</sub>
