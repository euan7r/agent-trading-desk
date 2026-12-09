# The New York session flag, on hourly bars

_This is the amendment at the foot of the specification. The shape thresholds were fitted on 80 four hour bars; on 80 hourly bars they describe a different shape, so this run gets no credit from that fitting and stands on its own._

_Written 2026-12-09 20:08 UTC, against `config/setup_ny_session_flag.md`, which was committed before the session breakdown of the existing trades had even finished running._

## The result

| | trades | per year | win rate | avg R | profit factor | max drawdown | 95% interval | verdict |
|---|--:|--:|--:|--:|--:|--:|--:|---|
| **New York — Walk forward 2021-2023** | 200 | 67 | 22% | -0.17 | 0.77 | -27% | -0.38 to +0.06 | not distinguishable from noise |
| Control, no session — Walk forward 2021-2023 | 235 | 78 | 17% | -0.31 | 0.63 | -35% | -0.50 to -0.11 | significant |
| New York — In sample 2014-2020 | 416 | 59 | 27% | +0.09 | 1.13 | -13% | -0.08 to +0.27 | not distinguishable from noise |
| Control, no session — In sample 2014-2020 | 530 | 76 | 23% | -0.07 | 0.89 | -26% | -0.21 to +0.08 | not distinguishable from noise |

At a 3R target the win rate needed to break even after costs is **26%**. New York walk forward came in at 22% over 200 trades.

**The session is worth +0.14R a trade walk forward**, measured against the identical rules with the session condition removed. That difference is what the whole hypothesis rests on, and it is inside the width of either interval.

New York's own interval runs -0.38 to +0.06 and includes zero: **not distinguishable from noise**.

### Every session, both periods, 3R

| | trades | per year | win rate | avg R | profit factor | max drawdown | 95% interval | verdict |
|---|--:|--:|--:|--:|--:|--:|--:|---|
| In sample 2014-2020 · New York (the hypothesis) · 3R | 416 | 59 | 27% | +0.09 | 1.13 | -13% | -0.08 to +0.27 | not distinguishable from noise |
| In sample 2014-2020 · London · 3R | 351 | 50 | 23% | -0.09 | 0.87 | -22% | -0.26 to +0.08 | not distinguishable from noise |
| In sample 2014-2020 · Asia · 3R | 429 | 61 | 20% | -0.19 | 0.75 | -38% | -0.34 to -0.03 | significant |
| In sample 2014-2020 · No session condition (control) · 3R | 530 | 76 | 23% | -0.07 | 0.89 | -26% | -0.21 to +0.08 | not distinguishable from noise |
| Walk forward 2021-2023 · New York (the hypothesis) · 3R | 200 | 67 | 22% | -0.17 | 0.77 | -27% | -0.38 to +0.06 | not distinguishable from noise |
| Walk forward 2021-2023 · London · 3R | 175 | 58 | 22% | -0.14 | 0.82 | -17% | -0.38 to +0.11 | not distinguishable from noise |
| Walk forward 2021-2023 · Asia · 3R | 201 | 67 | 23% | -0.09 | 0.87 | -14% | -0.32 to +0.14 | not distinguishable from noise |
| Walk forward 2021-2023 · No session condition (control) · 3R | 235 | 78 | 17% | -0.31 | 0.63 | -35% | -0.50 to -0.11 | significant |

Three sessions and a control were tested over 8 cells in all. A 95% interval is wrong one time in twenty, so about 0.4 nominally significant results are expected here on noise alone, which is to say roughly one in three reports like this one will show a flagged cell with nothing behind it. New York was named in advance, which is the only reason its number carries more weight than the others.

Asia fires 201 times walk forward. On hourly bars a bar falls cleanly inside one session, so this row is a real Asian session study, which is the whole reason this run exists.

## Against random entries

Same trades, same pairs and years, entered at random 4 hour opens with the same stop and target distances: the setup beat random in **5 of 20** runs, against a median random average of -0.06R.

## What was already known

Splitting the 810 break-and-reclaim trades by entry session, before this study was built, gave New York +0.03R in sample and -0.22R walk forward, no better than London. That was a different setup, so it did not settle this one, but it was not an encouraging prior and it was on the record beforehand.

