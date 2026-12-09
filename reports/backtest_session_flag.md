# The New York session flag

_Written 2026-12-09 19:33 UTC, against `config/setup_ny_session_flag.md`, which was committed before the session breakdown of the existing trades had even finished running._

## The result

| | trades | per year | win rate | avg R | profit factor | max drawdown | 95% interval | verdict |
|---|--:|--:|--:|--:|--:|--:|--:|---|
| **New York — Walk forward 2021-2023** | 65 | 22 | 26% | +0.04 | 1.05 | -8% | -0.39 to +0.48 | not distinguishable from noise |
| Control, no session — Walk forward 2021-2023 | 116 | 39 | 24% | -0.05 | 0.92 | -11% | -0.35 to +0.26 | not distinguishable from noise |
| New York — In sample 2014-2020 | 113 | 16 | 19% | -0.22 | 0.71 | -16% | -0.51 to +0.06 | not distinguishable from noise |
| Control, no session — In sample 2014-2020 | 283 | 40 | 21% | -0.17 | 0.78 | -25% | -0.35 to +0.03 | not distinguishable from noise |

At a 3R target the win rate needed to break even after costs is **25%**. New York walk forward came in at 26% over 65 trades.

**The session is worth +0.10R a trade walk forward**, measured against the identical rules with the session condition removed. That difference is what the whole hypothesis rests on, and it is inside the width of either interval.

New York's own interval runs -0.39 to +0.48 and includes zero: **not distinguishable from noise**.

### Every session, both periods, both targets

| | trades | per year | win rate | avg R | profit factor | max drawdown | 95% interval | verdict |
|---|--:|--:|--:|--:|--:|--:|--:|---|
| In sample 2014-2020 · New York (the hypothesis) · 3R | 113 | 16 | 19% | -0.22 | 0.71 | -16% | -0.51 to +0.06 | not distinguishable from noise |
| In sample 2014-2020 · New York (the hypothesis) · 4R | 112 | 16 | 15% | -0.24 | 0.71 | -16% | -0.56 to +0.11 | not distinguishable from noise |
| In sample 2014-2020 · London · 3R | 146 | 21 | 23% | -0.10 | 0.86 | -12% | -0.37 to +0.18 | not distinguishable from noise |
| In sample 2014-2020 · London · 4R | 136 | 19 | 20% | -0.01 | 0.97 | -15% | -0.34 to +0.36 | not distinguishable from noise |
| In sample 2014-2020 · Asia · 3R | 194 | 28 | 21% | -0.18 | 0.77 | -22% | -0.40 to +0.05 | not distinguishable from noise |
| In sample 2014-2020 · Asia · 4R | 173 | 25 | 17% | -0.13 | 0.83 | -20% | -0.40 to +0.15 | not distinguishable from noise |
| In sample 2014-2020 · No session condition (control) · 3R | 283 | 40 | 21% | -0.17 | 0.78 | -25% | -0.35 to +0.03 | not distinguishable from noise |
| In sample 2014-2020 · No session condition (control) · 4R | 229 | 33 | 18% | -0.08 | 0.89 | -18% | -0.35 to +0.18 | not distinguishable from noise |
| Walk forward 2021-2023 · New York (the hypothesis) · 3R | 65 | 22 | 26% | +0.04 | 1.05 | -8% | -0.39 to +0.48 | not distinguishable from noise |
| Walk forward 2021-2023 · New York (the hypothesis) · 4R | 63 | 21 | 19% | -0.05 | 0.93 | -10% | -0.53 to +0.43 | not distinguishable from noise |
| Walk forward 2021-2023 · London · 3R | 67 | 22 | 28% | +0.10 | 1.13 | -7% | -0.32 to +0.55 | not distinguishable from noise |
| Walk forward 2021-2023 · London · 4R | 66 | 22 | 26% | +0.24 | 1.31 | -8% | -0.24 to +0.77 | not distinguishable from noise |
| Walk forward 2021-2023 · Asia · 3R | 86 | 29 | 26% | +0.02 | 1.02 | -8% | -0.35 to +0.39 | not distinguishable from noise |
| Walk forward 2021-2023 · Asia · 4R | 73 | 24 | 26% | +0.30 | 1.39 | -6% | -0.18 to +0.85 | not distinguishable from noise |
| Walk forward 2021-2023 · No session condition (control) · 3R | 116 | 39 | 24% | -0.05 | 0.92 | -11% | -0.35 to +0.26 | not distinguishable from noise |
| Walk forward 2021-2023 · No session condition (control) · 4R | 101 | 34 | 22% | +0.06 | 1.07 | -11% | -0.32 to +0.48 | not distinguishable from noise |

Three sessions were tested. A 95% interval is wrong one time in twenty, so across three sessions and two targets roughly one nominally significant result is expected on noise alone, and a single flagged cell means little by itself. New York was named in advance, which is the only reason its number carries more weight than the others.

Asia fires 86 times walk forward, which is more than New York does. The 4 hour grid is aligned to the New York close, so a bar closing inside Tokyo hours also sits inside the late European afternoon for some of the year; read the Asia row as "a bar that closed while Tokyo was open" rather than as a clean Asian session study.

## Against random entries

Same trades, same pairs and years, entered at random 4 hour opens with the same stop and target distances: the setup beat random in **12 of 20** runs, against a median random average of +0.00R.

## What was already known

Splitting the 810 break-and-reclaim trades by entry session, before this study was built, gave New York +0.03R in sample and -0.22R walk forward, no better than London. That was a different setup, so it did not settle this one, but it was not an encouraging prior and it was on the record beforehand.

