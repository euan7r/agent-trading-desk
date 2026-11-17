# Backtest: the simple pin bar study (v2)

Generated 2026-11-17 00:04 UTC. This is a separate study from `backtest_stage_a.md`, which is untouched. Same engine, same data, same costs, same sizing and the same hard risk checks; only the entry rule differs.

## Summary

**No variant is significant in both periods.** On the primary setting (4R, no time stop), every variant's 95% bootstrap interval for average R includes zero in at least one period: on this data the simple pin bar cannot be told apart from chance.

**Does D beat A?** In sample D averages 0.22R over 106 trades against A's -0.02R over 235; walk forward D averages 0.70R over 53 against A's -0.20R over 119. D is ahead in 2 of the 2 periods. The swing level filter cuts the number of trades hard, which widens every interval: even where D looks better, the difference is well inside the noise in both periods.

**D is significant in walk forward only** (53 trades, average 0.70R, interval +0.04 to +1.36), and not in the in sample years (106 trades, 0.22R, -0.15 to +0.65). An edge that appears only in the later, smaller period is the wrong way round: a real one should have been visible in the years the idea came from. Treat it as a small sample that happened to run hot.

**How many flags to expect by chance.** Each period runs 24 configurations, and a 95% interval is wrong one time in twenty even when nothing is there, so roughly 1 would be flagged on noise alone. Flagged here: none in the in sample years; 6 in walk forward, all from variant D. The twelve settings inside one variant are the same trades with different exits, so they rise and fall together: a block of flags from a single variant is one result, not twelve, and it is the kind of block one lucky variant produces.

Read the verdict column, not the P&L column. A variant with 20 trades and a good average R is a coin that came up heads a few times.

### Variants

- **A: any pin (baseline)**
- **B: swept the previous day's extreme and closed back inside**
- **C: with the daily EMA 50 slope**
- **D: at a daily swing level from the last 60 days**

Common to all of them: a daily candle (17:00 New York close) whose wick is at least 2/3 of its range with the close in the opposite third; entry at the next London 4 hour open (ask for longs, bid for shorts, plus slippage); stop beyond the wick extreme by the spread; target a fixed multiple of the realised risk; one position per pair at a time; 0.5% of equity risked per trade.

## In sample 2014-2020: every pre-registered configuration

The primary result is in bold. The others are sensitivity checks: they are here so that a lucky setting cannot be presented as the headline.

| Config | Trades | /week | Win rate | Breakeven | Avg R | t | 95% CI | Expectancy | PF | Sharpe | Max DD | Verdict |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| A 3R | 245 | 0.67 | 27% | 25% | 0.09 | 0.80 | -0.12 to +0.32 | 43 | 1.11 | 0.34 | -8.2% | not distinguishable from noise |
| A 3R / 20d | 264 | 0.72 | 29% | 27% | 0.08 | 0.78 | -0.12 to +0.29 | 40 | 1.11 | 0.28 | -8.4% | not distinguishable from noise |
| **A 4R** | 235 | 0.64 | 20% | 20% | -0.02 | -0.19 | -0.28 to +0.23 | -16 | 0.96 | 0.00 | -11.8% | not distinguishable from noise |
| A 4R / 20d | 252 | 0.69 | 25% | 24% | 0.03 | 0.27 | -0.20 to +0.27 | 12 | 1.03 | 0.12 | -12.3% | not distinguishable from noise |
| A 5R | 207 | 0.57 | 15% | 17% | -0.08 | -0.50 | -0.37 to +0.21 | -42 | 0.89 | -0.18 | -15.0% | not distinguishable from noise |
| A 5R / 20d | 240 | 0.66 | 23% | 22% | 0.04 | 0.32 | -0.21 to +0.31 | 16 | 1.04 | 0.13 | -14.5% | not distinguishable from noise |
| B 3R | 185 | 0.51 | 25% | 25% | -0.01 | -0.06 | -0.27 to +0.25 | -8 | 0.98 | 0.03 | -11.1% | not distinguishable from noise |
| B 3R / 20d | 192 | 0.53 | 27% | 27% | -0.00 | -0.01 | -0.23 to +0.25 | -5 | 0.99 | -0.03 | -9.3% | not distinguishable from noise |
| **B 4R** | 177 | 0.48 | 19% | 20% | -0.07 | -0.48 | -0.35 to +0.21 | -38 | 0.90 | -0.10 | -9.5% | not distinguishable from noise |
| B 4R / 20d | 184 | 0.50 | 23% | 24% | -0.02 | -0.14 | -0.28 to +0.26 | -14 | 0.96 | -0.05 | -10.4% | not distinguishable from noise |
| B 5R | 157 | 0.43 | 14% | 17% | -0.16 | -0.97 | -0.47 to +0.18 | -79 | 0.80 | -0.36 | -14.2% | not distinguishable from noise |
| B 5R / 20d | 179 | 0.49 | 21% | 23% | -0.09 | -0.62 | -0.36 to +0.20 | -46 | 0.87 | -0.22 | -14.9% | not distinguishable from noise |
| C 3R | 147 | 0.40 | 29% | 25% | 0.14 | 0.94 | -0.13 to +0.44 | 68 | 1.18 | 0.38 | -11.4% | not distinguishable from noise |
| C 3R / 20d | 155 | 0.42 | 32% | 28% | 0.15 | 1.04 | -0.12 to +0.42 | 73 | 1.20 | 0.36 | -10.3% | not distinguishable from noise |
| **C 4R** | 142 | 0.39 | 24% | 20% | 0.19 | 1.08 | -0.16 to +0.55 | 96 | 1.22 | 0.38 | -12.3% | not distinguishable from noise |
| C 4R / 20d | 148 | 0.41 | 29% | 23% | 0.25 | 1.47 | -0.08 to +0.60 | 129 | 1.33 | 0.48 | -10.4% | not distinguishable from noise |
| C 5R | 138 | 0.38 | 22% | 17% | 0.35 | 1.61 | -0.09 to +0.78 | 181 | 1.40 | 0.47 | -11.0% | not distinguishable from noise |
| C 5R / 20d | 147 | 0.40 | 25% | 20% | 0.24 | 1.27 | -0.12 to +0.62 | 122 | 1.29 | 0.42 | -11.9% | not distinguishable from noise |
| D 3R | 112 | 0.31 | 32% | 25% | 0.28 | 1.60 | -0.04 to +0.64 | 148 | 1.41 | 0.62 | -9.1% | not distinguishable from noise |
| D 3R / 20d | 115 | 0.31 | 33% | 26% | 0.26 | 1.51 | -0.07 to +0.59 | 133 | 1.38 | 0.59 | -7.6% | not distinguishable from noise |
| **D 4R** | 106 | 0.29 | 25% | 20% | 0.22 | 1.07 | -0.15 to +0.65 | 112 | 1.28 | 0.42 | -8.2% | not distinguishable from noise |
| D 4R / 20d | 113 | 0.31 | 28% | 24% | 0.17 | 0.90 | -0.19 to +0.54 | 83 | 1.23 | 0.36 | -8.8% | not distinguishable from noise |
| D 5R | 102 | 0.28 | 18% | 17% | 0.06 | 0.25 | -0.36 to +0.53 | 22 | 1.06 | -0.02 | -11.5% | not distinguishable from noise |
| D 5R / 20d | 108 | 0.30 | 24% | 23% | 0.05 | 0.27 | -0.32 to +0.46 | 23 | 1.06 | 0.15 | -10.8% | not distinguishable from noise |

## Walk forward 2021-2023: every pre-registered configuration

The primary result is in bold. The others are sensitivity checks: they are here so that a lucky setting cannot be presented as the headline.

| Config | Trades | /week | Win rate | Breakeven | Avg R | t | 95% CI | Expectancy | PF | Sharpe | Max DD | Verdict |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| A 3R | 125 | 0.80 | 20% | 25% | -0.20 | -1.41 | -0.46 to +0.09 | -97 | 0.74 | -1.00 | -14.7% | not distinguishable from noise |
| A 3R / 20d | 130 | 0.83 | 21% | 26% | -0.21 | -1.50 | -0.47 to +0.07 | -98 | 0.73 | -1.11 | -15.3% | not distinguishable from noise |
| **A 4R** | 119 | 0.76 | 16% | 20% | -0.20 | -1.21 | -0.54 to +0.13 | -98 | 0.75 | -0.79 | -14.2% | not distinguishable from noise |
| A 4R / 20d | 123 | 0.79 | 17% | 22% | -0.23 | -1.49 | -0.53 to +0.08 | -111 | 0.71 | -1.02 | -16.6% | not distinguishable from noise |
| A 5R | 116 | 0.74 | 16% | 17% | -0.07 | -0.35 | -0.43 to +0.34 | -39 | 0.90 | -0.36 | -12.7% | not distinguishable from noise |
| A 5R / 20d | 125 | 0.80 | 16% | 20% | -0.19 | -1.09 | -0.51 to +0.16 | -91 | 0.76 | -0.76 | -14.8% | not distinguishable from noise |
| B 3R | 85 | 0.54 | 20% | 25% | -0.20 | -1.16 | -0.53 to +0.13 | -99 | 0.74 | -0.74 | -10.7% | not distinguishable from noise |
| B 3R / 20d | 87 | 0.56 | 23% | 26% | -0.11 | -0.64 | -0.44 to +0.24 | -58 | 0.84 | -0.52 | -8.9% | not distinguishable from noise |
| **B 4R** | 83 | 0.53 | 16% | 20% | -0.22 | -1.10 | -0.58 to +0.20 | -108 | 0.73 | -0.62 | -12.0% | not distinguishable from noise |
| B 4R / 20d | 84 | 0.54 | 17% | 22% | -0.23 | -1.22 | -0.59 to +0.15 | -115 | 0.70 | -0.76 | -13.3% | not distinguishable from noise |
| B 5R | 80 | 0.51 | 15% | 17% | -0.10 | -0.43 | -0.55 to +0.42 | -56 | 0.86 | -0.25 | -10.1% | not distinguishable from noise |
| B 5R / 20d | 84 | 0.54 | 17% | 20% | -0.15 | -0.68 | -0.54 to +0.29 | -76 | 0.81 | -0.45 | -10.7% | not distinguishable from noise |
| C 3R | 70 | 0.45 | 26% | 25% | 0.03 | 0.12 | -0.37 to +0.43 | 10 | 1.03 | -0.06 | -4.4% | not distinguishable from noise |
| C 3R / 20d | 72 | 0.46 | 26% | 27% | -0.01 | -0.03 | -0.38 to +0.40 | -6 | 0.98 | -0.15 | -4.9% | not distinguishable from noise |
| **C 4R** | 68 | 0.43 | 21% | 20% | 0.03 | 0.11 | -0.42 to +0.54 | 8 | 1.02 | 0.04 | -6.8% | not distinguishable from noise |
| C 4R / 20d | 71 | 0.45 | 21% | 23% | -0.06 | -0.27 | -0.48 to +0.39 | -34 | 0.91 | -0.17 | -6.9% | not distinguishable from noise |
| C 5R | 68 | 0.43 | 21% | 17% | 0.23 | 0.78 | -0.30 to +0.85 | 113 | 1.28 | 0.42 | -5.9% | not distinguishable from noise |
| C 5R / 20d | 71 | 0.45 | 21% | 20% | 0.06 | 0.25 | -0.42 to +0.59 | 27 | 1.07 | 0.12 | -6.0% | not distinguishable from noise |
| D 3R | 56 | 0.36 | 39% | 25% | 0.57 | 2.16 | +0.07 to +1.07 | 300 | 1.92 | 0.98 | -3.4% | significant |
| D 3R / 20d | 56 | 0.36 | 39% | 24% | 0.58 | 2.25 | +0.08 to +1.09 | 308 | 1.99 | 0.96 | -3.4% | significant |
| **D 4R** | 53 | 0.34 | 34% | 20% | 0.70 | 2.12 | +0.04 to +1.36 | 370 | 2.03 | 1.07 | -4.0% | significant |
| D 4R / 20d | 53 | 0.34 | 34% | 20% | 0.67 | 2.12 | +0.05 to +1.32 | 357 | 2.04 | 1.01 | -3.9% | significant |
| D 5R | 52 | 0.33 | 29% | 17% | 0.73 | 1.91 | +0.04 to +1.54 | 386 | 2.01 | 0.99 | -3.9% | significant |
| D 5R / 20d | 53 | 0.34 | 30% | 17% | 0.68 | 1.95 | +0.02 to +1.39 | 361 | 2.02 | 0.96 | -3.9% | significant |

## In sample 2014-2020: primary setting (4R, no time stop) in detail

### A: any pin (baseline)

| | Trades | Win rate | Avg R | t | 95% CI | Expectancy | PF | Max DD | Total P&L |
|---|---|---|---|---|---|---|---|---|---|
| All | 235 | 20% | -0.02 | -0.19 | -0.28 to +0.23 | -16 | 0.96 | -11.8% | -3,765 |
| pair EUR_USD | 86 | 26% | 0.28 | 1.17 | -0.19 to +0.74 | 127 | 1.36 | -4.6% | 10,906 |
| pair GBP_USD | 71 | 20% | -0.02 | -0.07 | -0.44 to +0.48 | -12 | 0.97 | -7.2% | -865 |
| pair USD_JPY | 78 | 13% | -0.36 | -1.90 | -0.68 to +0.02 | -177 | 0.58 | -15.2% | -13,806 |
| year 2014 | 31 | 6% | -0.68 | -3.04 | -1.00 to -0.20 | -325 | 0.26 | -11.8% | -10,071 |
| year 2015 | 32 | 25% | 0.25 | 0.64 | -0.53 to +1.03 | 108 | 1.32 | -4.4% | 3,450 |
| year 2016 | 37 | 22% | 0.08 | 0.23 | -0.60 to +0.76 | 35 | 1.09 | -5.5% | 1,311 |
| year 2017 | 28 | 21% | 0.07 | 0.17 | -0.65 to +0.78 | 27 | 1.07 | -3.3% | 751 |
| year 2018 | 33 | 24% | 0.21 | 0.55 | -0.40 to +0.97 | 92 | 1.25 | -3.3% | 3,026 |
| year 2019 | 37 | 22% | 0.08 | 0.23 | -0.60 to +0.75 | 36 | 1.09 | -3.4% | 1,345 |
| year 2020 | 37 | 16% | -0.19 | -0.62 | -0.73 to +0.48 | -97 | 0.76 | -5.8% | -3,576 |

Exits: stop_loss 189, take_profit 46.

Random entry baseline (same pairs, years, sides, stop and target distances and units, 20 runs): mean average R -0.11, mean P&L -12,131. The rule beat it in 14 of 20 runs.

### B: swept the previous day's extreme and closed back inside

| | Trades | Win rate | Avg R | t | 95% CI | Expectancy | PF | Max DD | Total P&L |
|---|---|---|---|---|---|---|---|---|---|
| All | 177 | 19% | -0.07 | -0.48 | -0.35 to +0.21 | -38 | 0.90 | -9.5% | -6,733 |
| pair EUR_USD | 66 | 21% | 0.06 | 0.23 | -0.40 to +0.59 | 23 | 1.06 | -5.8% | 1,507 |
| pair GBP_USD | 55 | 18% | -0.09 | -0.35 | -0.55 to +0.45 | -51 | 0.87 | -9.0% | -2,818 |
| pair USD_JPY | 56 | 16% | -0.20 | -0.81 | -0.65 to +0.34 | -97 | 0.76 | -9.7% | -5,422 |
| year 2014 | 23 | 9% | -0.57 | -1.89 | -1.01 to +0.08 | -279 | 0.36 | -8.2% | -6,418 |
| year 2015 | 22 | 23% | 0.13 | 0.29 | -0.55 to +1.04 | 58 | 1.16 | -5.5% | 1,278 |
| year 2016 | 27 | 22% | 0.11 | 0.27 | -0.63 to +1.04 | 49 | 1.13 | -3.3% | 1,317 |
| year 2017 | 23 | 17% | -0.13 | -0.33 | -0.79 to +0.74 | -66 | 0.83 | -3.4% | -1,521 |
| year 2018 | 30 | 20% | -0.00 | -0.01 | -0.67 to +0.83 | -7 | 0.98 | -4.2% | -217 |
| year 2019 | 24 | 21% | 0.04 | 0.09 | -0.80 to +0.87 | 16 | 1.04 | -3.3% | 375 |
| year 2020 | 28 | 18% | -0.11 | -0.30 | -0.82 to +0.61 | -55 | 0.85 | -4.2% | -1,547 |

Exits: stop_loss 144, take_profit 33.

Random entry baseline (same pairs, years, sides, stop and target distances and units, 20 runs): mean average R -0.03, mean P&L -2,895. The rule beat it in 10 of 20 runs.

### C: with the daily EMA 50 slope

| | Trades | Win rate | Avg R | t | 95% CI | Expectancy | PF | Max DD | Total P&L |
|---|---|---|---|---|---|---|---|---|---|
| All | 142 | 24% | 0.19 | 1.08 | -0.16 to +0.55 | 96 | 1.22 | -12.3% | 13,567 |
| pair EUR_USD | 59 | 29% | 0.44 | 1.47 | -0.16 to +1.03 | 227 | 1.57 | -5.5% | 13,377 |
| pair GBP_USD | 39 | 23% | 0.15 | 0.44 | -0.49 to +0.79 | 80 | 1.18 | -3.8% | 3,101 |
| pair USD_JPY | 44 | 18% | -0.09 | -0.32 | -0.66 to +0.47 | -66 | 0.86 | -12.2% | -2,912 |
| year 2014 | 12 | 42% | 1.08 | 1.45 | -0.17 to +2.33 | 544 | 2.86 | -2.5% | 6,526 |
| year 2015 | 14 | 36% | 0.78 | 1.18 | -0.29 to +2.21 | 418 | 2.18 | -3.7% | 5,847 |
| year 2016 | 20 | 15% | -0.25 | -0.62 | -1.00 to +0.50 | -143 | 0.70 | -7.6% | -2,862 |
| year 2017 | 24 | 17% | -0.17 | -0.44 | -0.80 to +0.66 | -98 | 0.78 | -6.5% | -2,357 |
| year 2018 | 25 | 32% | 0.60 | 1.25 | -0.20 to +1.60 | 316 | 1.82 | -2.6% | 7,900 |
| year 2019 | 22 | 27% | 0.36 | 0.74 | -0.55 to +1.27 | 202 | 1.48 | -3.4% | 4,451 |
| year 2020 | 25 | 12% | -0.40 | -1.21 | -1.00 to +0.40 | -238 | 0.54 | -5.9% | -5,939 |

Exits: stop_loss 108, take_profit 34.

Random entry baseline (same pairs, years, sides, stop and target distances and units, 20 runs): mean average R 0.04, mean P&L 2,802. The rule beat it in 16 of 20 runs.

### D: at a daily swing level from the last 60 days

| | Trades | Win rate | Avg R | t | 95% CI | Expectancy | PF | Max DD | Total P&L |
|---|---|---|---|---|---|---|---|---|---|
| All | 106 | 25% | 0.22 | 1.07 | -0.15 to +0.65 | 112 | 1.28 | -8.2% | 11,898 |
| pair EUR_USD | 39 | 26% | 0.28 | 0.79 | -0.36 to +1.05 | 150 | 1.39 | -4.9% | 5,853 |
| pair GBP_USD | 33 | 21% | 0.06 | 0.16 | -0.55 to +0.82 | 16 | 1.04 | -8.1% | 512 |
| pair USD_JPY | 34 | 26% | 0.32 | 0.83 | -0.41 to +1.06 | 163 | 1.42 | -3.6% | 5,534 |
| year 2014 | 13 | 8% | -0.62 | -1.61 | -1.00 to +0.15 | -305 | 0.33 | -4.0% | -3,971 |
| year 2015 | 18 | 33% | 0.67 | 1.16 | -0.45 to +1.78 | 317 | 1.97 | -2.8% | 5,701 |
| year 2016 | 17 | 29% | 0.47 | 0.82 | -0.42 to +1.65 | 237 | 1.63 | -2.5% | 4,024 |
| year 2017 | 15 | 13% | -0.34 | -0.74 | -1.00 to +0.66 | -178 | 0.61 | -3.1% | -2,668 |
| year 2018 | 13 | 31% | 0.54 | 0.80 | -0.62 to +1.69 | 271 | 1.77 | -3.6% | 3,520 |
| year 2019 | 13 | 38% | 0.92 | 1.31 | -0.23 to +2.08 | 499 | 2.46 | -2.1% | 6,488 |
| year 2020 | 17 | 18% | -0.12 | -0.25 | -1.00 to +0.76 | -70 | 0.85 | -5.0% | -1,196 |

Exits: stop_loss 80, take_profit 26.

Random entry baseline (same pairs, years, sides, stop and target distances and units, 20 runs): mean average R -0.14, mean P&L -7,918. The rule beat it in 20 of 20 runs.

## Walk forward 2021-2023: primary setting (4R, no time stop) in detail

### A: any pin (baseline)

| | Trades | Win rate | Avg R | t | 95% CI | Expectancy | PF | Max DD | Total P&L |
|---|---|---|---|---|---|---|---|---|---|
| All | 119 | 16% | -0.20 | -1.21 | -0.54 to +0.13 | -98 | 0.75 | -14.2% | -11,685 |
| pair EUR_USD | 43 | 16% | -0.19 | -0.67 | -0.66 to +0.39 | -89 | 0.77 | -6.4% | -3,845 |
| pair GBP_USD | 34 | 12% | -0.41 | -1.48 | -0.86 to +0.17 | -192 | 0.53 | -9.1% | -6,517 |
| pair USD_JPY | 42 | 19% | -0.05 | -0.16 | -0.65 to +0.55 | -32 | 0.92 | -5.3% | -1,323 |
| year 2021 | 38 | 16% | -0.21 | -0.71 | -0.74 to +0.44 | -106 | 0.74 | -7.3% | -4,027 |
| year 2022 | 43 | 14% | -0.30 | -1.14 | -0.77 to +0.28 | -143 | 0.65 | -11.3% | -6,132 |
| year 2023 | 38 | 18% | -0.08 | -0.26 | -0.61 to +0.58 | -40 | 0.89 | -6.1% | -1,525 |

Exits: stop_loss 100, take_profit 19.

Random entry baseline (same pairs, years, sides, stop and target distances and units, 20 runs): mean average R 0.17, mean P&L 9,096. The rule beat it in 0 of 20 runs.

### B: swept the previous day's extreme and closed back inside

| | Trades | Win rate | Avg R | t | 95% CI | Expectancy | PF | Max DD | Total P&L |
|---|---|---|---|---|---|---|---|---|---|
| All | 83 | 16% | -0.22 | -1.10 | -0.58 to +0.20 | -108 | 0.73 | -12.0% | -8,958 |
| pair EUR_USD | 37 | 14% | -0.33 | -1.15 | -0.87 to +0.21 | -159 | 0.61 | -8.0% | -5,883 |
| pair GBP_USD | 21 | 19% | -0.05 | -0.11 | -0.76 to +0.90 | -25 | 0.93 | -4.0% | -535 |
| pair USD_JPY | 25 | 16% | -0.20 | -0.54 | -0.80 to +0.60 | -102 | 0.74 | -3.4% | -2,540 |
| year 2021 | 31 | 16% | -0.20 | -0.59 | -0.84 to +0.45 | -100 | 0.76 | -6.9% | -3,087 |
| year 2022 | 25 | 12% | -0.40 | -1.21 | -1.00 to +0.20 | -192 | 0.54 | -5.7% | -4,789 |
| year 2023 | 27 | 19% | -0.08 | -0.20 | -0.82 to +0.66 | -40 | 0.89 | -5.4% | -1,082 |

Exits: stop_loss 70, take_profit 13.

Random entry baseline (same pairs, years, sides, stop and target distances and units, 20 runs): mean average R 0.05, mean P&L 1,977. The rule beat it in 0 of 20 runs.

### C: with the daily EMA 50 slope

| | Trades | Win rate | Avg R | t | 95% CI | Expectancy | PF | Max DD | Total P&L |
|---|---|---|---|---|---|---|---|---|---|
| All | 68 | 21% | 0.03 | 0.11 | -0.42 to +0.54 | 8 | 1.02 | -6.8% | 545 |
| pair EUR_USD | 26 | 19% | -0.04 | -0.11 | -0.81 to +0.73 | -27 | 0.93 | -3.5% | -707 |
| pair GBP_USD | 19 | 16% | -0.21 | -0.49 | -1.00 to +0.58 | -109 | 0.74 | -4.0% | -2,073 |
| pair USD_JPY | 23 | 26% | 0.30 | 0.64 | -0.57 to +1.17 | 145 | 1.39 | -2.4% | 3,325 |
| year 2021 | 21 | 24% | 0.19 | 0.39 | -0.53 to +1.14 | 87 | 1.23 | -3.5% | 1,831 |
| year 2022 | 23 | 17% | -0.13 | -0.33 | -0.79 to +0.74 | -69 | 0.83 | -5.0% | -1,598 |
| year 2023 | 24 | 21% | 0.04 | 0.09 | -0.59 to +0.87 | 13 | 1.03 | -4.4% | 312 |

Exits: stop_loss 54, take_profit 14.

Random entry baseline (same pairs, years, sides, stop and target distances and units, 20 runs): mean average R 0.34, mean P&L 11,704. The rule beat it in 2 of 20 runs.

### D: at a daily swing level from the last 60 days

| | Trades | Win rate | Avg R | t | 95% CI | Expectancy | PF | Max DD | Total P&L |
|---|---|---|---|---|---|---|---|---|---|
| All | 53 | 34% | 0.70 | 2.12 | +0.04 to +1.36 | 370 | 2.03 | -4.0% | 19,610 |
| pair EUR_USD | 16 | 38% | 0.87 | 1.40 | -0.38 to +2.12 | 455 | 2.35 | -2.7% | 7,285 |
| pair GBP_USD | 19 | 26% | 0.31 | 0.60 | -0.48 to +1.37 | 163 | 1.40 | -2.7% | 3,098 |
| pair USD_JPY | 18 | 39% | 0.94 | 1.59 | -0.17 to +2.05 | 513 | 2.53 | -1.6% | 9,227 |
| year 2021 | 14 | 29% | 0.43 | 0.68 | -0.65 to +1.50 | 211 | 1.60 | -3.0% | 2,956 |
| year 2022 | 19 | 37% | 0.84 | 1.48 | -0.21 to +1.89 | 435 | 2.23 | -4.0% | 8,265 |
| year 2023 | 20 | 35% | 0.75 | 1.37 | -0.25 to +1.75 | 419 | 2.13 | -2.2% | 8,388 |

Exits: stop_loss 35, take_profit 18.

Random entry baseline (same pairs, years, sides, stop and target distances and units, 20 runs): mean average R 0.02, mean P&L 761. The rule beat it in 19 of 20 runs.

## How to read this

- R is P&L over the risk taken at the fill (entry to stop), so costs are inside every R.
- The breakeven win rate is what these realised winners and losers need just to pay for themselves. A win rate below it loses money however good the average R looks.
- The 95% interval is a percentile bootstrap of average R over 10,000 resamples of the trades. It makes no assumption that R multiples are normal, which they are not.
- An interval that includes zero means this data cannot distinguish the result from noise. That is the most common honest answer with a few dozen trades.
- The in sample period is where the idea came from. Only the walk forward numbers carry weight, and the 2024 onwards holdout has not been opened.
