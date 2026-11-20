# Break and reclaim — pre-registered setup specification

Written 2026-11-20, from Euan's description, **before any data for it was looked at**.
Revised the same day, still before any data: swing highs qualify on one rejection, and the
windows between break, manipulation and reclaim were tightened to match how quickly he says
the sequence plays out.

Everything in this file is fixed. If the study fails, it fails against this document. Nothing here
may be changed on the basis of a result; a change after a result is a new study with a new date and
the old one stays in the repository.

## Why this exists

Every study so far tested a 4H bull flag: stage A, the pin bar study, the calibration of a detector
against 603 labelled charts, and the eye test on Euan's own calls. All of them found nothing, and
the eye test found that his own takes did not beat the ones he rejected.

Euan's account of what he actually trades, given on 2026-11-20, is not that setup. The flag is not
the thing. The sequence is: a level breaks on the 4H, price holds above it, then a pin sweeps back
down through the level and rejects it, and price reclaims the high it made after the break. The 1H
flag, if it appears at all, is a bonus rather than a condition.

So the null results so far are about a pattern he does not trade, and this is the first test of the
one he does.

## The sequence

Long side only, for the reason the calibration established: he took 61% of bull candidates and 9%
of bear ones, and confirmed the asymmetry is real.

1. **The level.** Either of:
   - a **4H swing high** — a fractal high with two bars either side, confirmed before the break —
     rejected **at least once**; or
   - **any other price level** rejected **at least twice**.

   A rejection is a distinct visit: price comes within 0.25 ATR of the level and leaves again.
   Measured on 4H bars, using only bars that closed before the break. A swing high needs only one
   rejection because the swing itself is the rejection; a level that is not a swing has to earn it.
2. **The break.** A 4H candle **closes** above the level by at least 0.25 × 4H ATR. Wicks through it
   do not count. The highest high reached between the break and the manipulation is the
   **reclaim high**.
3. **The hold.** Price stays above the level on a closing basis for at least 1 and at most **12** 4H
   bars after the break. A close back below it before the manipulation voids the setup. Twelve bars
   is two trading days: the sequence Euan describes is quick, and a slow one is a different animal.
4. **The manipulation.** A 4H candle whose **low** reaches back below the level — sweeping the area
   the break left untested — and whose **close** is back above it, with a lower wick of at least
   half the candle's range. This is the rejection.
5. **The reclaim, which is the entry trigger.** Within **10** 4H bars of the manipulation, price
   trades back up to the reclaim high from step 2. Entry is the next 1H open after the 4H bar that
   reclaims it, at the ask, plus the engine's slippage.

   The ten bar limit is what stands in for "with momentum". Euan's description is that price moves
   back up to the high almost straight after the rejection; a reclaim that takes a fortnight is not
   the same event, whatever the chart ends up looking like. How long it actually took is recorded on
   every trade, so the effect of being quicker or slower can be read afterwards rather than guessed
   at now.
6. **The daily context, recorded but not required.** Whether the daily candle in force at the break
   was a bullish pin, a bullish engulfing, a sweep-and-break, or part of a bullish trend by the
   swing structure. Recorded on every trade so its effect can be measured afterwards.
7. **The 1H flag, recorded but not required.** Whether a shallow consolidation — retracing no more
   than a third of the leg from the manipulation low to the reclaim high, over 3 to 12 1H bars —
   formed before entry. Recorded on every trade.

## The trade

- **Stop**: the low of the daily candle in force at the manipulation, minus 0.1 × daily ATR. If that
  exceeds the playbook's 1.5 × daily ATR cap, `risk.py` refuses the trade and it is not taken; the
  refusals are counted and reported.
- **Target**: fixed 3R from the realised entry. 4R reported alongside as a pre-registered
  sensitivity, never as a menu to choose from.
- **Size**: 0.5% of equity, fixed, through `size_for_risk`, with every hard check in `risk.py`.
- **One position per pair** at a time. Correlation between pairs is deliberately ignored in this
  study: the question is whether an independent edge exists at all. It becomes a risk question only
  if the answer is yes.

### Size is not scaled by the flag, and this is deliberate

Euan's instinct is to size up when the 1H flag appears. That may well be right, and this study will
not do it. Scaling size by a feature and measuring whether the feature helps, in the same run,
cannot answer the question: a good result would be unreadable, because it could come from the
feature or from the extra size. So every trade is the same size, the flag is recorded, and the
trades with it are compared with the trades without it. If the flag group is better, sizing up is
justified by evidence rather than by instinct, and is applied afterwards.

The same holds for the daily context and for trailing stops.

## Universe and periods

- **Pairs**: the 28 major and cross pairs among AUD, CAD, CHF, EUR, GBP, JPY, NZD and USD. Euan
  trades this across all of them, and three pairs gave intervals a full R wide.
- **In sample**: 2014-01-01 to 2021-01-01. Reported, and not evidence: everything before this
  document was fitted on those years.
- **Walk forward**: 2021-01-01 to 2024-01-01. The honest read.
- **Holdout**: 2024 onwards, sealed. Opening it requires an explicit instruction and is logged.

## What gets reported, whatever it says

Trades, trades per year, win rate against the breakeven win rate after costs, average R, expectancy,
profit factor, Sharpe, maximum drawdown, by pair and by year; a 95% bootstrap interval on average R
with anything spanning zero flagged as not distinguishable from noise; the comparison against random
entries with the same stops and targets; and the three recorded features — daily context, 1H flag,
trailing versus fixed — each as a split of the same trades.

## Pre-registered alternatives

Reported in full, never used to pick a winner:

- target 3R (primary) and 4R;
- levels qualified by one rejection on a swing high (primary) and by two on everything;
- exit fixed (primary) and trailing behind the 4H swing lows;
- entry on the reclaim (primary) and on the 1H flag completing where one exists.
