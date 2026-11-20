# Break and reclaim

_Written 2026-11-20 03:06 UTC, against the specification in `config/setup_break_and_reclaim.md`, which was committed before any data for this setup was looked at._

## The result

| | trades | per year | win rate | avg R | profit factor | Sharpe | max drawdown | 95% interval | verdict |
|---|--:|--:|--:|--:|--:|--:|--:|--:|---|
| **Walk forward 2021-2023 — primary** | 286 | 95 | 19% | -0.23 | 0.70 | -1.50 | -30% | -0.42 to -0.05 | significant |
| In sample 2014-2020 — primary | 524 | 75 | 24% | -0.03 | 0.94 | -0.24 | -19% | -0.19 to +0.11 | not distinguishable from noise |

The win rate needed to break even after costs at a 3R target is **25%**. Walk forward it came in at 19% over 286 trades.

**The setup lost money in the years nobody tuned anything on.** It is not a close call that better exits would rescue: the average trade is negative before any of the alternatives are considered.

### Frequency

Across 28 pairs the sequence fired **286 times in three years** walk forward and 524 times in seven years in sample — a trade every week or two, which is what Euan said to expect and is enough to measure properly. The three pair studies before this one never had that.

### Every pre-registered alternative

| | trades | per year | win rate | avg R | profit factor | Sharpe | max drawdown | 95% interval | verdict |
|---|--:|--:|--:|--:|--:|--:|--:|--:|---|
| In sample 2014-2020 · primary (3R, swing highs) | 524 | 75 | 24% | -0.03 | 0.94 | -0.24 | -19% | -0.19 to +0.11 | not distinguishable from noise |
| In sample 2014-2020 · 4R | 431 | 62 | 19% | -0.07 | 0.89 | -0.36 | -27% | -0.25 to +0.11 | not distinguishable from noise |
| In sample 2014-2020 · two rejections | 536 | 77 | 24% | -0.06 | 0.90 | -0.39 | -27% | -0.20 to +0.09 | not distinguishable from noise |
| In sample 2014-2020 · 1H flag required | 170 | 24 | 22% | -0.13 | 0.83 | -0.40 | -15% | -0.37 to +0.13 | not distinguishable from noise |
| Walk forward 2021-2023 · primary (3R, swing highs) | 286 | 95 | 19% | -0.23 | 0.70 | -1.50 | -30% | -0.42 to -0.05 | significant |
| Walk forward 2021-2023 · 4R | 229 | 76 | 15% | -0.26 | 0.68 | -1.35 | -29% | -0.48 to -0.02 | significant |
| Walk forward 2021-2023 · two rejections | 283 | 94 | 18% | -0.28 | 0.64 | -1.81 | -33% | -0.45 to -0.10 | significant |
| Walk forward 2021-2023 · 1H flag required | 57 | 19 | 23% | -0.09 | 0.87 | -0.30 | -11% | -0.51 to +0.40 | not distinguishable from noise |

These are reported because they were fixed in advance, not so that the best one can be adopted. The trailing stop alternative in the spec is **not yet implemented**: the engine exits on a fixed stop and target, and adding a trail is a change to shared code that this study has not made. It is outstanding, not quietly dropped.

## The three recorded features

The spec records these and does not require them, and every trade is the same size whatever they say, so the comparison is readable.

### A 1 hour flag before entry

**In sample 2014-2020**

| | trades | avg R | 95% interval | verdict |
|---|--:|--:|--:|---|
| no | 491 | -0.03 | -0.19 to +0.12 | not distinguishable from noise |
| yes | 33 | -0.03 | -0.52 to +0.57 | not distinguishable from noise |

**Walk forward 2021-2023**

| | trades | avg R | 95% interval | verdict |
|---|--:|--:|--:|---|
| no | 266 | -0.25 | -0.43 to -0.06 | significant |
| yes | 20 | -0.00 | -0.80 to +0.80 | not distinguishable from noise |

### The daily context at the break

**In sample 2014-2020**

| | trades | avg R | 95% interval | verdict |
|---|--:|--:|--:|---|
| engulfing | 76 | -0.21 | -0.58 to +0.16 | not distinguishable from noise |
| none | 223 | +0.15 | -0.09 to +0.40 | not distinguishable from noise |
| pin | 102 | -0.22 | -0.53 to +0.10 | not distinguishable from noise |
| sweep | 14 | +0.14 | -0.72 to +1.00 | not distinguishable from noise |
| trend | 109 | -0.12 | -0.42 to +0.21 | not distinguishable from noise |

**Walk forward 2021-2023**

| | trades | avg R | 95% interval | verdict |
|---|--:|--:|--:|---|
| engulfing | 36 | -0.22 | -0.67 to +0.33 | not distinguishable from noise |
| none | 123 | -0.42 | -0.68 to -0.16 | significant |
| pin | 55 | -0.28 | -0.64 to +0.16 | not distinguishable from noise |
| sweep | 9 | -0.11 | -1.00 to +1.22 | too few trades (9) |
| trend | 63 | +0.14 | -0.30 to +0.65 | not distinguishable from noise |

### How quickly the reclaim came

**In sample 2014-2020**

| | trades | avg R | 95% interval | verdict |
|---|--:|--:|--:|---|
| 1 to 3 bars | 427 | -0.03 | -0.19 to +0.14 | not distinguishable from noise |
| 4 to 10 bars | 97 | -0.05 | -0.38 to +0.32 | not distinguishable from noise |

**Walk forward 2021-2023**

| | trades | avg R | 95% interval | verdict |
|---|--:|--:|--:|---|
| 1 to 3 bars | 257 | -0.26 | -0.44 to -0.07 | significant |
| 4 to 10 bars | 29 | -0.04 | -0.59 to +0.65 | not distinguishable from noise |

## Against random entries

Same trades, same pairs and years, entered at random 4 hour opens with the same stop and target distances: the setup beat random in **0 of 20** runs, against a median random average of -0.02R.

## What happens to the spec now

Nothing. `config/setup_break_and_reclaim.md` is the document this was run against and it does not change on the basis of this result. A different definition of any step is a new study, with a new specification, a new date and this one left in the repository beside it.

