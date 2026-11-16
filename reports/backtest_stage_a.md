# Backtest stage A: the playbook as mechanical rules

Generated 2026-11-16 10:59 UTC. Pairs EUR_USD, GBP_USD, USD_JPY. OANDA practice bid/ask candles, daily cut at 17:00 New York. Account GBP, starting equity 100,000, risk per trade 0.5%, slippage 0.2 pips, minimum R:R 2.0, maximum stop 1.5 x daily ATR.

The rules are the strictest literal reading of `config/playbook.md` (see `agent_desk/backtest/rules.py`). Decisions use completed bars only; entry at the next London or New York 4 hour open, ask for longs, bid for shorts, plus slippage; stops and targets resolved on 1 hour bars with the stop assumed first when both are hit in one bar. Sizing and hard risk checks are the live desk's own code. The consensus gate is assumed to agree (full size): this measures the technical rules alone, so the live desk, which needs macro agreement too, would take a subset of these trades.

## Holdout 2024 onwards: sealed

Not evaluated. Run with `--use-holdout` to open it; every use is logged in `reports/holdout_uses.log`.

## In sample 2014 to 2020

| | Trades | Per week | Win rate | Avg R | Expectancy | Profit factor | Sharpe | Max drawdown | Total P&L |
|---|---|---|---|---|---|---|---|---|---|
| All setups | 242 | 0.66 | 19% | 0.11 | 37 | 1.12 | 0.23 | -7.7% | 8,845 |
| setup fakeout | 220 | 0.60 | 20% | 0.17 | 63 | 1.21 | 0.35 | -7.5% | 13,896 |
| setup pin_bar_rejection | 4 | 0.01 | 50% | 0.75 | 321 | 2.47 | 0.29 | -0.4% | 1,285 |
| setup trend_continuation | 18 | 0.05 | 6% | -0.82 | -352 | 0.14 | -1.13 | -6.3% | -6,335 |
| pair EUR_USD | 71 | 0.19 | 23% | 0.45 | 157 | 1.53 | 0.39 | -4.2% | 11,154 |
| pair GBP_USD | 88 | 0.24 | 22% | 0.19 | 83 | 1.28 | 0.27 | -6.3% | 7,338 |
| pair USD_JPY | 83 | 0.23 | 14% | -0.28 | -116 | 0.65 | -0.49 | -13.1% | -9,647 |

Signals 571, traded 242. Exits: stop_loss 195, take_profit 47. Signals not traded: position already open 220, REJECTED 85, price moved through a level before the entry 24.

By year (in sample):

| | Trades | Per week | Win rate | Avg R | Expectancy | Profit factor | Sharpe | Max drawdown | Total P&L |
|---|---|---|---|---|---|---|---|---|---|
| year 2014 | 26 | 0.50 | 12% | -0.53 | -192 | 0.38 | -1.78 | -5.0% | -5,000 |
| year 2015 | 35 | 0.67 | 14% | 0.74 | 249 | 1.76 | 0.78 | -5.7% | 8,720 |
| year 2016 | 36 | 0.69 | 19% | 0.04 | -2 | 0.99 | 0.14 | -4.2% | -63 |
| year 2017 | 34 | 0.65 | 26% | 0.15 | 56 | 1.19 | 0.39 | -3.5% | 1,898 |
| year 2018 | 47 | 0.90 | 17% | -0.11 | -42 | 0.87 | -0.27 | -5.7% | -1,959 |
| year 2019 | 28 | 0.54 | 29% | 0.47 | 200 | 1.75 | 0.50 | -2.6% | 5,592 |
| year 2020 | 36 | 0.69 | 19% | -0.02 | -10 | 0.97 | 0.01 | -4.0% | -343 |

Random entry baseline (same pairs, years, sides, stop and target distances and units; 20 runs):

| | Avg R | Win rate | Expectancy | Total P&L |
|---|---|---|---|---|
| Rules | 0.11 | 19% | 37 | 8,845 |
| Random, mean | -0.08 | 18% | -33 | -7,926 |
| Random, best of 20 | 0.07 | | | 7,335 |

The rules beat the random baseline in 20 of 20 runs.

## Walk forward 2021 to 2023 (rules fixed)

| | Trades | Per week | Win rate | Avg R | Expectancy | Profit factor | Sharpe | Max drawdown | Total P&L |
|---|---|---|---|---|---|---|---|---|---|
| All setups | 134 | 0.86 | 16% | -0.17 | -68 | 0.76 | -0.99 | -14.3% | -9,053 |
| setup fakeout | 124 | 0.79 | 16% | -0.20 | -77 | 0.72 | -0.88 | -11.5% | -9,573 |
| setup pin_bar_rejection | 1 | 0.01 | 0% | -1.00 | -353 | 0.00 | -0.57 | -0.4% | -353 |
| setup trend_continuation | 9 | 0.06 | 22% | 0.29 | 97 | 1.33 | -0.44 | -2.7% | 873 |
| pair EUR_USD | 42 | 0.27 | 17% | -0.15 | -49 | 0.83 | -0.81 | -5.3% | -2,076 |
| pair GBP_USD | 49 | 0.31 | 10% | -0.63 | -213 | 0.29 | -1.99 | -10.4% | -10,432 |
| pair USD_JPY | 43 | 0.27 | 23% | 0.31 | 80 | 1.32 | 0.37 | -2.4% | 3,455 |
| year 2021 | 42 | 0.81 | 12% | -0.40 | -142 | 0.54 | -2.00 | -7.1% | -5,971 |
| year 2022 | 45 | 0.86 | 13% | -0.34 | -120 | 0.59 | -1.41 | -7.0% | -5,412 |
| year 2023 | 47 | 0.90 | 23% | 0.18 | 50 | 1.20 | 0.10 | -4.5% | 2,330 |

Signals 323, traded 134. Exits: stop_loss 112, take_profit 22. Signals not traded: position already open 130, REJECTED 50, price moved through a level before the entry 9.

Random entry baseline (same pairs, years, sides, stop and target distances and units; 20 runs):

| | Avg R | Win rate | Expectancy | Total P&L |
|---|---|---|---|---|
| Rules | -0.17 | 16% | -68 | -9,053 |
| Random, mean | -0.04 | 18% | -12 | -1,670 |
| Random, best of 20 | 0.32 | | | 14,110 |

The rules beat the random baseline in 3 of 20 runs.

## Overfitting checks (in sample only)

Each parameter is varied on its own with the others at their playbook values. Stable results across the row mean the edge does not depend on one lucky setting.

**wick_ratio**

| | Trades | Per week | Win rate | Avg R | Expectancy | Profit factor | Sharpe | Max drawdown | Total P&L |
|---|---|---|---|---|---|---|---|---|---|
| wick_ratio = 0.6 | 241 | 0.66 | 20% | 0.13 | 43 | 1.14 | 0.25 | -6.7% | 10,471 |
| wick_ratio = 0.65 | 242 | 0.66 | 19% | 0.11 | 37 | 1.12 | 0.23 | -7.7% | 8,845 |
| wick_ratio = 0.667 | 242 | 0.66 | 19% | 0.11 | 37 | 1.12 | 0.23 | -7.7% | 8,845 |
| wick_ratio = 0.7 | 239 | 0.65 | 20% | 0.13 | 47 | 1.15 | 0.28 | -7.7% | 11,199 |
| wick_ratio = 0.75 | 239 | 0.65 | 20% | 0.13 | 47 | 1.15 | 0.28 | -7.7% | 11,199 |

**atr_buffer**

| | Trades | Per week | Win rate | Avg R | Expectancy | Profit factor | Sharpe | Max drawdown | Total P&L |
|---|---|---|---|---|---|---|---|---|---|
| atr_buffer = 0.1 | 266 | 0.73 | 18% | 0.03 | 9 | 1.03 | 0.08 | -12.3% | 2,263 |
| atr_buffer = 0.2 | 242 | 0.66 | 19% | 0.11 | 37 | 1.12 | 0.23 | -7.7% | 8,845 |
| atr_buffer = 0.3 | 214 | 0.59 | 21% | 0.02 | -2 | 0.99 | 0.03 | -10.8% | -510 |

**max_stop_atr**

| | Trades | Per week | Win rate | Avg R | Expectancy | Profit factor | Sharpe | Max drawdown | Total P&L |
|---|---|---|---|---|---|---|---|---|---|
| max_stop_atr = 1 | 237 | 0.65 | 19% | 0.10 | 34 | 1.11 | 0.20 | -7.5% | 8,039 |
| max_stop_atr = 1.25 | 244 | 0.67 | 19% | 0.10 | 34 | 1.11 | 0.20 | -7.7% | 8,175 |
| max_stop_atr = 1.5 | 242 | 0.66 | 19% | 0.11 | 37 | 1.12 | 0.23 | -7.7% | 8,845 |
| max_stop_atr = 2 | 242 | 0.66 | 19% | 0.11 | 37 | 1.12 | 0.23 | -7.7% | 8,845 |

**min_rr**

| | Trades | Per week | Win rate | Avg R | Expectancy | Profit factor | Sharpe | Max drawdown | Total P&L |
|---|---|---|---|---|---|---|---|---|---|
| min_rr = 1.5 | 245 | 0.67 | 20% | 0.11 | 36 | 1.12 | 0.23 | -7.1% | 8,823 |
| min_rr = 2 | 242 | 0.66 | 19% | 0.11 | 37 | 1.12 | 0.23 | -7.7% | 8,845 |
| min_rr = 2.5 | 243 | 0.67 | 18% | 0.02 | -1 | 1.00 | 0.02 | -10.2% | -322 |
| min_rr = 3 | 229 | 0.63 | 17% | 0.02 | -1 | 1.00 | 0.00 | -8.4% | -324 |

**Monte Carlo** (the same trades in 1000 random orders): maximum drawdown median -11.5%, 95th percentile -17.8%, 99th percentile -20.8%, worst -24.1%.

## How to read this

- Expectancy and P&L are in account currency per trade; R is P&L over the risk at entry (fill to stop).
- Sharpe uses daily P&L over starting equity, flat days included, no risk free rate. Max drawdown is from the equity peak.
- A stop hit and a target hit inside the same 1 hour bar is counted as a stop. Spread, slippage and the 1.5 x ATR maximum stop are all applied.
- The in sample period is where the rules were written. Only the walk forward and (once opened) holdout numbers say anything about the future.
