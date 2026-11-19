# Flag calibration, phase 1

_Written 2026-11-19 00:21 UTC. No trade outcome is used anywhere in this report._

## What this found

**The level break is the decision.** On the 430 bull candidates answered with the tick boxes in use, Euan took 99% of the ones where he ticked *pole broke a level* (138 of 140) and 5% of the ones where he did not. That is a correlation of +0.92 with his own answer. A retest says nearly the same thing (+0.79); a pin at the end of the flag says much less (+0.37). Flag geometry is not what he is judging; a broken level is.

**The detector does not see the same levels he does.** Its level test fires on 401 of those 430 candidates, where he ticks 140. His are very nearly a subset of its own — 4 he ticked that it missed — so it is not wrong about where levels are, it is far too generous about which ones matter. Every stricter definition of a level was tried, 81 of them, and the best reaches +0.19 against his ticks, so what makes a level worth breaking, to him, is not pivot size, age, prominence or how often it had been touched.

**The shape fit now clears its noise bar, and is still nearly useless.** With 500 bull answers instead of 70, the tuned thresholds reach +0.20 on the tuning years, where reshuffled answers average +0.10 and none of 1,000 matched the real one, and they hold up on the held back years at +0.16: 64% of what they take, he takes, against a 39% base rate. But they take only 11 of 150 candidates. A real edge, found by shape alone, and a far smaller one than the sentence about levels above.

**A caution on the tick boxes.** A 99% against 5% split is cleaner than annotations usually are. The boxes may be recording the reason he takes a trade, or they may be recording that he liked it; nothing here separates those two. What they do establish is what he says he is looking at, and it is not the geometry.

## What was labelled

- 500 candidates with a Take or Reject answer; 195 takes, 305 rejects (39% take rate).
- Unsure answers are excluded, not counted as rejects.
- Tuning saw the first 350 by trigger date (2014-01-15 to 2018-10-15); the last 150 (2018-11-02 to 2020-12-29) were scored once, at the end.

## The detector

A flag is a pole then a consolidation, read at the close of the trigger bar and never after it:

- **pole**: 3 to 10 four hour bars, at least `min_pole_atr` ATRs tall, with net move over ground covered at least `min_pole_efficiency`;
- **flag**: 3 to 12 bars whose whole range is at most `max_flag_range` of the pole, giving back no more than `max_retrace` of it and running no more than 25% past it;
- **level break**: the pole closed through a swing level the market had drawn *before the pole began* (a pivot with two bars either side, so it is invisible for two more bars);
- **retest**: the flag came back within `retest_atr` ATRs of that level and still closed beyond it;
- **pin**: the trigger bar's wick is at least half its range, the right way round.

The last three are conditions the tuning may require or ignore.

## How it was tuned

405 combinations, fixed before any score was read: `min_pole_atr` [1.5, 2.0, 2.5], `min_pole_efficiency` [0.5, 0.6, 0.7], `max_flag_range` [0.4, 0.6, 0.75], `max_retrace` [0.4, 0.55, 0.7], and which of the level break, retest and pin are required.

Ranked by Matthews correlation. Agreement on its own would crown a detector that rejects everything, since two answers in three are rejects; F1 would crown one that takes everything. This rewards neither.

### What the search is worth

Searching 405 combinations finds *something* even when there is nothing to find. To measure that, his answers were reshuffled 1,000 times with the detectors left alone, and the best correlation the whole grid reached was recorded each time.

- On reshuffled answers the best of the grid averaged **+0.10** (median +0.10, 95th percentile +0.16, highest +0.23).
- On his real answers the best of the grid reached **+0.20**, which matches the reshuffled average. 0% of the reshuffles did at least as well.

There is no reading of that other than the plain one: the winning thresholds are what searching noise looks like.

### The five that scored best on the tuning years

| rank | thresholds | correlation | agreement | precision | recall |
|--:|---|--:|--:|--:|--:|
| 1 | `pole>=2.0ATR eff>=0.6 flag<=0.6 retrace<=0.55 [pin]` | +0.20 | 63% | 72% | 15% |
| 2 | `pole>=2.0ATR eff>=0.6 flag<=0.6 retrace<=0.7 [pin]` | +0.20 | 63% | 72% | 15% |
| 3 | `pole>=2.0ATR eff>=0.6 flag<=0.75 retrace<=0.55 [pin]` | +0.20 | 63% | 72% | 15% |
| 4 | `pole>=2.0ATR eff>=0.6 flag<=0.6 retrace<=0.55 [break+pin]` | +0.20 | 63% | 72% | 15% |
| 5 | `pole>=2.0ATR eff>=0.6 flag<=0.6 retrace<=0.7 [break+pin]` | +0.20 | 63% | 72% | 15% |

The winner is `pole>=2.0ATR eff>=0.6 flag<=0.6 retrace<=0.55 [pin]`. Only this one was taken to the held back years; the other 404 were not scored there, so the number below is the one honest reading of it.

## The result

| | answers | both take | false alarm | missed | both reject | agreement | precision | recall | false alarms | correlation |
|---|--:|--:|--:|--:|--:|--:|--:|--:|--:|--:|
| Detector, tuning years | 350 | 21 | 8 | 120 | 201 | 63% | 72% | 15% | 4% | +0.20 |
| **Detector, held back years** | 150 | 7 | 4 | 47 | 92 | 66% | 64% | 13% | 4% | +0.16 |
| Reject everything, held back | 150 | 0 | 0 | 54 | 96 | 64% | 0% | 0% | 0% | +0.00 |
| Take everything, held back | 150 | 54 | 96 | 0 | 0 | 36% | 36% | 100% | 100% | +0.00 |
| Take every bull, held back | 150 | 54 | 96 | 0 | 0 | 36% | 36% | 100% | 100% | +0.00 |

Precision is how many of the detector's takes Euan also took; with a 39% take rate in the set, anything near that is no information at all.

## Each side on its own

The two directions are not the same problem — Euan trades the long side and avoids the short — so each was fitted separately: the same 405 combinations, the same first 70% by date within that direction, scored once on the rest, and the same reshuffle test of the search itself.

| fitted on | answers | takes | tuning | held back | the bar to clear | reshuffles that beat it |
|---|--:|--:|--:|--:|--:|--:|
| bulls only | 500 | 195 | +0.20 | **+0.16** | +0.16 | 0% |
| the other side | 86 | 8 | +0.36 | **-0.06** | +0.43 | 23% |

"The bar to clear" is the 95th percentile of what the same search reaches on reshuffled answers. The bull fit clears it, on 500 answers; it did not when there were 70 of them. The short side still does not, and with eight takes in the whole set it never will.

## What the tick boxes say

The boxes were only used on the second batch, so these 430 answers are the whole of the evidence. The first 200 were answered before Euan started ticking, and counting their blank boxes as confident "no"s would invent 200 answers he never gave.

| he ticked | how often | he took those | he took the rest | correlation with his answer |
|---|--:|--:|--:|--:|
| pole broke a level | 140 of 430 | **99%** (95% to 100%) | 5% | +0.92 |
| retest of the level | 111 of 430 | **99%** (95% to 100%) | 13% | +0.79 |
| pin at the end of the flag | 33 of 430 | **97%** (85% to 99%) | 30% | +0.37 |

A level break on its own separates his answers better than every threshold in the shape grid put together. That is the finding this phase was for.

### Does the detector see what he sees

| feature | both say yes | detector only | he only | neither | agreement | correlation |
|---|--:|--:|--:|--:|--:|--:|
| pole broke a level | 136 | 265 | 4 | 25 | 37% | +0.11 |
| retest of the level | 57 | 112 | 54 | 207 | 61% | +0.15 |
| pin at the end of the flag | 23 | 50 | 10 | 347 | 86% | +0.40 |

The level row is the one that matters. The detector almost never misses a level he saw, and claims many he did not: it treats every two bar pivot in the window as a level. The retest row inherits the same problem, since a retest is of a level. The pin is the closest match of the three, and the least useful of the three.

The level grid asked whether a stricter pivot would land on his: bigger pivots (up to 4 bars either side), older ones (up to 25 bars before the pole), ones standing clear of their neighbours (up to 2.0 ATR) and ones price had returned to (up to 3 times). The best of the 81 is `side=4 prom>=0.0 age>=0 touches>=1` at +0.19, still claiming 220 levels he did not tick. None of these is what he means.

### Where the disagreement sits

| split | answers | takes | detector takes | agreement | correlation |
|---|--:|--:|--:|--:|--:|
| direction: bull | 500 | 195 | 40 | 64% | +0.19 |
| pair: EUR_USD | 157 | 58 | 13 | 66% | +0.20 |
| pair: GBP_USD | 168 | 75 | 14 | 59% | +0.16 |
| pair: USD_JPY | 175 | 62 | 13 | 67% | +0.20 |
| year: 2014 | 58 | 28 | 7 | 60% | +0.28 |
| year: 2015 | 76 | 29 | 7 | 63% | +0.12 |
| year: 2016 | 63 | 24 | 8 | 62% | +0.09 |
| year: 2017 | 87 | 39 | 5 | 61% | +0.27 |
| year: 2018 | 74 | 23 | 2 | 72% | +0.25 |
| year: 2019 | 68 | 27 | 6 | 63% | +0.17 |
| year: 2020 | 74 | 25 | 5 | 68% | +0.15 |

## What could not be checked

The three tick boxes on the labelling page — pole broke a level, retest of the level, pin at the end of the flag — were not used on any of the 200 candidates, and no notes were left. So the detector's level break, retest and pin tests have no answers of Euan's to be measured against. They are in the grid as conditions the tuning could require, but whether they match what he means by those words is untested.

## Examples

The pale band is the pole the detector found, the dashed blue line the level it says the pole broke, and the right hand edge is the trigger bar. Nothing after it existed when the call was made.

### Matches (28 in total, first 10 shown)

**1. EUR_USD bull · 2014-03-07 02:00 UTC · Euan: take · detector: take**

![matches 1](flag_calibration/match_01.png)

**2. USD_JPY bull · 2014-03-07 02:00 UTC · Euan: take · detector: take**

![matches 2](flag_calibration/match_02.png)

**3. GBP_USD bull · 2014-05-06 21:00 UTC · Euan: take · detector: take**

![matches 3](flag_calibration/match_03.png)

**4. GBP_USD bull · 2014-06-13 13:00 UTC · Euan: take · detector: take**

![matches 4](flag_calibration/match_04.png)

**5. USD_JPY bull · 2014-07-31 01:00 UTC · Euan: take · detector: take**

![matches 5](flag_calibration/match_05.png)

**6. USD_JPY bull · 2014-11-11 18:00 UTC · Euan: take · detector: take**

![matches 6](flag_calibration/match_06.png)

**7. GBP_USD bull · 2015-05-08 13:00 UTC · Euan: take · detector: take**

![matches 7](flag_calibration/match_07.png)

**8. USD_JPY bull · 2015-06-07 21:00 UTC · Euan: take · detector: take**

![matches 8](flag_calibration/match_08.png)

**9. EUR_USD bull · 2015-07-22 01:00 UTC · Euan: take · detector: take**

![matches 9](flag_calibration/match_09.png)

**10. GBP_USD bull · 2015-12-04 06:00 UTC · Euan: take · detector: take**

![matches 10](flag_calibration/match_10.png)

### Misses (167 in total, first 10 shown)

**1. GBP_USD bull · 2014-01-22 22:00 UTC · Euan: take · detector: reject**

![misses 1](flag_calibration/miss_01.png)

**2. USD_JPY bull · 2014-02-18 14:00 UTC · Euan: take · detector: reject**

![misses 2](flag_calibration/miss_02.png)

**3. EUR_USD bull · 2014-03-02 22:00 UTC · Euan: take · detector: reject**

![misses 3](flag_calibration/miss_03.png)

**4. USD_JPY bull · 2014-03-20 05:00 UTC · Euan: take · detector: reject**

![misses 4](flag_calibration/miss_04.png)

**5. USD_JPY bull · 2014-03-31 01:00 UTC · Euan: take · detector: reject**

![misses 5](flag_calibration/miss_05.png)

**6. EUR_USD bull · 2014-04-10 09:00 UTC · Euan: take · detector: reject**

![misses 6](flag_calibration/miss_06.png)

**7. GBP_USD bull · 2014-04-16 17:00 UTC · Euan: take · detector: reject**

![misses 7](flag_calibration/miss_07.png)

**8. USD_JPY bull · 2014-04-16 21:00 UTC · Euan: take · detector: reject**

![misses 8](flag_calibration/miss_08.png)

**9. EUR_USD bull · 2014-04-28 21:00 UTC · Euan: take · detector: reject**

![misses 9](flag_calibration/miss_09.png)

**10. EUR_USD bull · 2014-05-01 17:00 UTC · Euan: take · detector: reject**

![misses 10](flag_calibration/miss_10.png)

### False alarms (12 in total, first 10 shown)

**1. GBP_USD bull · 2014-08-18 13:00 UTC · Euan: reject · detector: take**

![false alarms 1](flag_calibration/false_alarm_01.png)

**2. GBP_USD bull · 2015-02-04 06:00 UTC · Euan: reject · detector: take**

![false alarms 2](flag_calibration/false_alarm_02.png)

**3. EUR_USD bull · 2015-03-23 01:00 UTC · Euan: reject · detector: take**

![false alarms 3](flag_calibration/false_alarm_03.png)

**4. GBP_USD bull · 2015-07-15 05:00 UTC · Euan: reject · detector: take**

![false alarms 4](flag_calibration/false_alarm_04.png)

**5. EUR_USD bull · 2016-03-17 21:00 UTC · Euan: reject · detector: take**

![false alarms 5](flag_calibration/false_alarm_05.png)

**6. GBP_USD bull · 2016-04-26 21:00 UTC · Euan: reject · detector: take**

![false alarms 6](flag_calibration/false_alarm_06.png)

**7. USD_JPY bull · 2016-05-30 13:00 UTC · Euan: reject · detector: take**

![false alarms 7](flag_calibration/false_alarm_07.png)

**8. USD_JPY bull · 2016-07-11 21:00 UTC · Euan: reject · detector: take**

![false alarms 8](flag_calibration/false_alarm_08.png)

**9. EUR_USD bull · 2019-04-14 21:00 UTC · Euan: reject · detector: take**

![false alarms 9](flag_calibration/false_alarm_09.png)

**10. USD_JPY bull · 2019-12-13 10:00 UTC · Euan: reject · detector: take**

![false alarms 10](flag_calibration/false_alarm_10.png)

## Where this leaves phase 2

The question phase 1 set out to answer is answered, and the answer is not the one the grid was built for. Euan is not judging the pole and the flag; he is judging whether the move broke a level that mattered, and the flag is where he waits. A detector that cannot tell his levels from the hundreds of other pivots on the chart cannot reproduce his decisions, however its thresholds are set.

What I would do next, in order:

1. **Teach the detector his levels.** There are now 140 charts where he says a level was broken and 290 where he says one was not, which is a clean, well posed labelling problem in its own right — much better posed than the take or reject one. Pivot size, age, prominence and prior touches are ruled out; what is left to try is the shape of the approach to the level, how long price spent beneath it, whether it was the extreme of a larger swing, and round numbers.
2. **Ask him to mark a few.** Twenty charts with the level drawn on by hand would say more than another grid search. The ones to show him are the 220 where the detector insists there was a level and he says there was not.
3. **Keep the shape fit as a tiebreak, not a rule.** It is real now, but it takes 11 candidates in 150 and would trade a handful of times a year.
4. **Do not backtest any of this yet.** Nothing here has seen a trade outcome, which is the point; a detector that does not yet reproduce the decision is not ready to have its P&L measured.

