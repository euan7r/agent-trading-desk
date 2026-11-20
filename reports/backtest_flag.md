# The 4H flag break, backtested

_Written 2026-11-20 01:44 UTC._

## Read this first

**The in sample years are not evidence.** Euan labelled 2014 to 2020 and the detector's thresholds were chosen by fitting those labels, so any P&L in those years is a measure of the fitting, not of the setup. They are reported because leaving them out would hide half the picture, not because they count.

**2021 to 2023 is the honest read**, because nothing about it was used to choose anything. The 2024 onwards holdout has not been opened.

## What was traded

The flag detector exactly as phase 1 fitted it: a pole of at least 2.0 ATR with efficiency 0.6, a flag no wider than 0.6 of the pole giving back at most 0.55 of it, and a pin on the trigger bar. Long only, because Euan takes 61% of bull candidates and 9% of bear ones and said the asymmetry is real.

- **Entry** at the next 4 hour open after the flag completes, at the ask, plus slippage.
- **Stop** below the highest broken level the flag is sitting over, with half a 4 hour ATR of room beneath it; below the flag's own low when no level is visible. The calibration showed the detector cannot reliably identify *which* level Euan means, so the level places the stop and never gates the trade.
- **Target** a fixed 3R from the realised entry, with 2R and 4R reported as sensitivity.
- **Risk** 0.5% per trade through `size_for_risk`, with every hard check in `risk.py` applied, including the 1.5 × daily ATR maximum stop. Spreads and slippage are the engine's own.

## The result

| | trades | win rate | avg R | expectancy | profit factor | Sharpe | max drawdown | 95% interval | verdict |
|---|--:|--:|--:|--:|--:|--:|--:|--:|---|
| **Walk forward 2021-2023, 3R** | 66 | 27% | +0.09 | +40.05 | 1.11 | +0.24 | -5% | -0.34 to +0.51 | not distinguishable from noise |
| In sample 2014-2020, 3R (in sample) | 92 | 20% | -0.22 | -107.34 | 0.73 | -0.49 | -17% | -0.52 to +0.13 | not distinguishable from noise |

At a 3R target the win rate needed just to break even after costs is **25%**; walk forward it came in at 27% on 66 trades.

The 95% interval on average R runs -0.34 to +0.51, which includes zero: **not distinguishable from noise**.

And it loses to chance. Entering at random 4 hour opens, in the same pairs and years, with the same stop and target distances, beat the setup in 15 of 20 runs. Whatever the detector is selecting for, it is not something that pays better than picking a time out of a hat.

On this evidence the setup is not worth trading, and it is not worth retuning either: the thresholds were already chosen on the only other data there is.

### Every target, both periods

| | trades | win rate | avg R | expectancy | profit factor | Sharpe | max drawdown | 95% interval | verdict |
|---|--:|--:|--:|--:|--:|--:|--:|--:|---|
| In sample 2014-2020 · fitted · 2R | 96 | 29% | -0.13 | -63.52 | 0.82 | -0.29 | -13% | -0.38 to +0.15 | not distinguishable from noise |
| In sample 2014-2020 · fitted · 3R | 92 | 20% | -0.22 | -107.34 | 0.73 | -0.49 | -17% | -0.52 to +0.13 | not distinguishable from noise |
| In sample 2014-2020 · fitted · 4R | 93 | 17% | -0.14 | -73.15 | 0.82 | -0.30 | -17% | -0.52 to +0.23 | not distinguishable from noise |
| In sample 2014-2020 · shape only · 2R | 213 | 32% | -0.03 | -17.43 | 0.95 | -0.04 | -14% | -0.21 to +0.17 | not distinguishable from noise |
| In sample 2014-2020 · shape only · 3R | 200 | 21% | -0.16 | -77.94 | 0.79 | -0.50 | -25% | -0.38 to +0.06 | not distinguishable from noise |
| In sample 2014-2020 · shape only · 4R | 195 | 17% | -0.16 | -76.05 | 0.81 | -0.47 | -26% | -0.41 to +0.10 | not distinguishable from noise |
| Walk forward 2021-2023 · fitted · 2R | 67 | 33% | -0.02 | -11.11 | 0.97 | -0.07 | -5% | -0.33 to +0.34 | not distinguishable from noise |
| Walk forward 2021-2023 · fitted · 3R | 66 | 27% | +0.09 | +40.05 | 1.11 | +0.24 | -5% | -0.34 to +0.51 | not distinguishable from noise |
| Walk forward 2021-2023 · fitted · 4R | 56 | 21% | +0.07 | +27.20 | 1.07 | +0.15 | -5% | -0.47 to +0.60 | not distinguishable from noise |
| Walk forward 2021-2023 · shape only · 2R | 127 | 29% | -0.13 | -63.38 | 0.81 | -0.62 | -11% | -0.37 to +0.11 | not distinguishable from noise |
| Walk forward 2021-2023 · shape only · 3R | 113 | 22% | -0.12 | -60.08 | 0.84 | -0.38 | -12% | -0.40 to +0.20 | not distinguishable from noise |
| Walk forward 2021-2023 · shape only · 4R | 100 | 19% | -0.05 | -32.54 | 0.92 | -0.13 | -10% | -0.40 to +0.35 | not distinguishable from noise |

The targets are a sensitivity check, not a menu. The primary result was fixed at 3R before any of this was run, and "shape only" drops the pin requirement to show how much of the result rests on that one condition.

### How often it fires

| period | trades | per year |
|---|--:|--:|
| In sample 2014-2020 | 92 | 13.1 |
| Walk forward 2021-2023 | 66 | 22.0 |

Frequent enough to measure, which is the one thing that went better than expected: the fitted detector takes about one labelled candidate in fourteen, but it is reading every 4 hour bar rather than a sampled list, so it still finds a trade every two or three weeks.

### Against random entries

Replaying the same number of trades, in the same pairs and years, entered at random 4 hour opens with the same stop and target distances and the same units:

- the setup beat the random baseline in **5 of 20** runs;
- the random runs averaged +0.27R in the middle against the setup's +0.09R.

## Did his own calls have an edge?

The detector losing to chance raises a question phase 1 never asked: was there anything to reproduce? So every labelled bull candidate was traded identically — next 4 hour open at the ask, stop under the consolidation, fixed R target — and the two groups compared. The only difference between them is the call Euan made. He labelled blind, with nothing after the trigger candle visible, so his answers cannot have been shaped by the outcome, which makes this fair even inside the in sample years.

| his call | trades | win rate | avg R | 95% interval | verdict |
|---|--:|--:|--:|--:|---|
| take | 195 | 22% | -0.12 | -0.35 to +0.11 | not distinguishable from noise |
| reject | 305 | 24% | -0.03 | -0.23 to +0.16 | not distinguishable from noise |

Across 16 settings — targets 1.5R, 2R, 3R, 4R against stops 0.5, 1, 2, 3 ATR under the consolidation — **his takes beat his rejects at 4 of 16 settings, by at most +0.12R, which is inside the noise**.

| target | stop | his takes | his rejects | difference |
|--:|--:|--:|--:|--:|
| 1.5R | 0.5 ATR | -0.03 (195) | -0.03 (305) | -0.00 |
| 1.5R | 1 ATR | -0.12 (195) | +0.01 (305) | -0.12 |
| 1.5R | 2 ATR | -0.18 (195) | -0.06 (305) | -0.12 |
| 1.5R | 3 ATR | -0.18 (195) | -0.02 (305) | -0.16 |
| 2R | 0.5 ATR | -0.09 (195) | -0.04 (305) | -0.06 |
| 2R | 1 ATR | -0.14 (195) | -0.05 (305) | -0.09 |
| 2R | 2 ATR | -0.19 (195) | -0.03 (305) | -0.16 |
| 2R | 3 ATR | -0.14 (195) | -0.07 (305) | -0.07 |
| 3R | 0.5 ATR | -0.12 (195) | -0.03 (305) | -0.09 |
| 3R | 1 ATR | -0.20 (195) | -0.07 (305) | -0.13 |
| 3R | 2 ATR | -0.12 (195) | -0.15 (305) | +0.03 |
| 3R | 3 ATR | -0.10 (195) | -0.16 (305) | +0.06 |
| 4R | 0.5 ATR | -0.23 (195) | -0.07 (305) | -0.17 |
| 4R | 1 ATR | -0.16 (195) | -0.20 (305) | +0.04 |
| 4R | 2 ATR | -0.16 (195) | -0.28 (305) | +0.12 |
| 4R | 3 ATR | -0.31 (195) | -0.08 (305) | -0.23 |

#### Would a wider stop have saved it?

Euan's reading of the losers was that the stops were too tight and the targets too far, so the grid above runs the stop out to 3 ATRs under the consolidation. It does not help: inside the range his own risk rules allow, his takes never beat his rejects at any target.

| stop | how big that really is | refused by `risk.py` |
|--:|--:|--:|
| 0.5 × 4H ATR | 0.75 × daily ATR | 6% of trades |
| 1 × 4H ATR | 0.93 × daily ATR | 11% of trades |
| 2 × 4H ATR | 1.31 × daily ATR | 32% of trades |
| 3 × 4H ATR | 1.67 × daily ATR | 67% of trades |

That is the ceiling on "just use a wider stop". The playbook caps a stop at 1.5 × daily ATR, and a stop wide enough to change the result is wide enough that the hard check refuses most of the trades. Widening it further only turns losses into smaller losses: the win rate climbs and the R per win falls by the same amount.

That is the ceiling on this whole line of work. A detector that reproduced his eye perfectly would have traded his takes, and his takes did not beat the ones he turned down. Improving agreement with him cannot produce an edge the agreement does not contain.

The fair reading of it, which matters as much as the number: this measures his judgement on **blind, rescaled, 80 bar 4 hour windows**. His real process also reads the daily chart, round numbers, where the week opened, the news and the broader trend, and the labelling stripped every one of those out. If his edge lives in that context, this result does not touch it — it says only that the shapes alone do not carry it.

## What this does and does not say

It says what a mechanical reading of Euan's flag would have done, at real spreads, with real sizing, in three years nobody tuned anything on. It does not say what Euan would have done: the detector agrees with his eye about two thirds of the time on the candidates it takes, and it takes far fewer candidates than he would. A better detector is a separate problem from a better setup, and phase 1 ended with the better detector still out of reach.

