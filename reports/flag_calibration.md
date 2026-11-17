# Flag calibration, phase 1

_Written 2026-11-17 01:26 UTC. No trade outcome is used anywhere in this report._

## What this found

**The tuned detector does not reproduce Euan's eye.** Its correlation with his answers is +0.16 on the years it was tuned on and +0.11 on the years held back, where 0 is guessing. It agrees with 38% of the held back answers, which is worse than simply rejecting every candidate (70%), and it raises a false alarm on 85% of the ones he rejected. Reshuffling his answers at random and searching the same grid does *better* than the real answers do, more often than not, which is the clearest way of saying the thresholds found nothing.

**One thing does predict his answers: direction.** Taking every bull candidate and rejecting every bear one — not a flag rule at all — scores +0.53 and +0.60 on the two periods, agreeing with 81% of the held back answers. He took 61% of the bull candidates and 9% of the bear ones. Asked about it, Euan confirmed the asymmetry is real: bear flags genuinely look worse to him. So the detector was fitted to each direction on its own as well — and that fails too, for the reasons in the next section.

## What was labelled

- 156 candidates with a Take or Reject answer; 51 takes, 105 rejects (33% take rate).
- Unsure answers are excluded, not counted as rejects.
- Tuning saw the first 109 by trigger date (2014-03-02 to 2018-11-02); the last 47 (2018-11-19 to 2020-12-16) were scored once, at the end.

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

- On reshuffled answers the best of the grid averaged **+0.18** (median +0.18, 95th percentile +0.28, highest +0.40).
- On his real answers the best of the grid reached **+0.16**, which is below the reshuffled average. 62% of the reshuffles did at least as well.

There is no reading of that other than the plain one: the winning thresholds are what searching noise looks like.

### The five that scored best on the tuning years

| rank | thresholds | correlation | agreement | precision | recall |
|--:|---|--:|--:|--:|--:|
| 1 | `pole>=1.5ATR eff>=0.5 flag<=0.75 retrace<=0.7 [break]` | +0.16 | 41% | 36% | 97% |
| 2 | `pole>=2.5ATR eff>=0.6 flag<=0.6 retrace<=0.4 [break+retest]` | +0.15 | 67% | 55% | 16% |
| 3 | `pole>=2.5ATR eff>=0.6 flag<=0.6 retrace<=0.55 [break+retest]` | +0.15 | 67% | 55% | 16% |
| 4 | `pole>=2.5ATR eff>=0.6 flag<=0.6 retrace<=0.7 [break+retest]` | +0.15 | 67% | 55% | 16% |
| 5 | `pole>=2.5ATR eff>=0.6 flag<=0.75 retrace<=0.4 [break+retest]` | +0.15 | 67% | 55% | 16% |

The winner is `pole>=1.5ATR eff>=0.5 flag<=0.75 retrace<=0.7 [break]`. Only this one was taken to the held back years; the other 404 were not scored there, so the number below is the one honest reading of it.

## The result

| | answers | both take | false alarm | missed | both reject | agreement | precision | recall | false alarms | correlation |
|---|--:|--:|--:|--:|--:|--:|--:|--:|--:|--:|
| Detector, tuning years | 109 | 36 | 63 | 1 | 9 | 41% | 36% | 97% | 88% | +0.16 |
| **Detector, held back years** | 47 | 13 | 28 | 1 | 5 | 38% | 32% | 93% | 85% | +0.11 |
| Reject everything, held back | 47 | 0 | 0 | 14 | 33 | 70% | 0% | 0% | 0% | +0.00 |
| Take everything, held back | 47 | 14 | 33 | 0 | 0 | 30% | 30% | 100% | 100% | +0.00 |
| Take every bull, held back | 47 | 12 | 7 | 2 | 26 | 81% | 63% | 86% | 21% | +0.60 |

Precision is how many of the detector's takes Euan also took; with a 33% take rate in the set, anything near that is no information at all.

## Fitted to each direction on its own

Since the two directions are not the same problem, each was given its own fit: the same 405 combinations, the same first-70%-by-date split within that direction, scored once on the rest, and the same reshuffle test of the search itself.

| fitted on | answers | takes | tuning | held back | the bar to clear | reshuffles that beat it |
|---|--:|--:|--:|--:|--:|--:|
| every candidate | 156 | 51 | +0.16 | **+0.11** | +0.28 | 62% |
| bulls only | 70 | 43 | +0.28 | **+0.16** | +0.37 | 35% |
| bears only | 86 | 8 | +0.36 | **-0.06** | +0.43 | 23% |

"The bar to clear" is the 95th percentile of what the same search reaches on reshuffled answers: a result below it is indistinguishable from the search doing its job on noise. **Not one of the three clears its own bar.**

The bull-only fit is the most promising of them and still is not usable. It reaches +0.28 where the reshuffles average their best at +0.24, and on the held back bulls it takes 1 of 21 candidates — too few calls to read anything into, whatever the precision on them happens to be.

The bear-only fit is the clearest illustration of why the reshuffle test is here: it scores +0.36 on the half it was tuned on and -0.06 on the half it was not, off 6 takes. That is a fit to six answers, not a rule.

### Where the disagreement sits

| split | answers | takes | detector takes | agreement | correlation |
|---|--:|--:|--:|--:|--:|
| direction: bear | 86 | 8 | 77 | 17% | -0.02 |
| direction: bull | 70 | 43 | 63 | 69% | +0.32 |
| pair: EUR_USD | 56 | 16 | 49 | 38% | +0.12 |
| pair: GBP_USD | 50 | 20 | 46 | 48% | +0.24 |
| pair: USD_JPY | 50 | 15 | 45 | 36% | +0.07 |
| year: 2014 | 19 | 4 | 18 | 26% | +0.12 |
| year: 2015 | 27 | 12 | 24 | 48% | +0.08 |
| year: 2016 | 24 | 9 | 22 | 46% | +0.23 |
| year: 2017 | 18 | 6 | 14 | 56% | +0.38 |
| year: 2018 | 23 | 6 | 23 | 26% | +0.00 |
| year: 2019 | 22 | 6 | 18 | 36% | +0.02 |
| year: 2020 | 23 | 8 | 21 | 43% | +0.23 |

## What could not be checked

The three tick boxes on the labelling page — pole broke a level, retest of the level, pin at the end of the flag — were not used on any of the 200 candidates, and no notes were left. So the detector's level break, retest and pin tests have no answers of Euan's to be measured against. They are in the grid as conditions the tuning could require, but whether they match what he means by those words is untested.

## Examples

The pale band is the pole the detector found, the dashed blue line the level it says the pole broke, and the right hand edge is the trigger bar. Nothing after it existed when the call was made.

### Matches (49 in total, first 10 shown)

**1. EUR_USD bull · 2014-03-02 22:00 UTC · Euan: take · detector: take**

![matches 1](flag_calibration/match_01.png)

**2. USD_JPY bull · 2014-03-31 01:00 UTC · Euan: take · detector: take**

![matches 2](flag_calibration/match_02.png)

**3. GBP_USD bull · 2014-06-13 13:00 UTC · Euan: take · detector: take**

![matches 3](flag_calibration/match_03.png)

**4. GBP_USD bull · 2014-08-27 21:00 UTC · Euan: take · detector: take**

![matches 4](flag_calibration/match_04.png)

**5. USD_JPY bull · 2015-02-09 02:00 UTC · Euan: take · detector: take**

![matches 5](flag_calibration/match_05.png)

**6. GBP_USD bear · 2015-03-20 01:00 UTC · Euan: take · detector: take**

![matches 6](flag_calibration/match_06.png)

**7. GBP_USD bull · 2015-05-08 13:00 UTC · Euan: take · detector: take**

![matches 7](flag_calibration/match_07.png)

**8. EUR_USD bull · 2015-05-12 17:00 UTC · Euan: take · detector: take**

![matches 8](flag_calibration/match_08.png)

**9. GBP_USD bull · 2015-06-03 01:00 UTC · Euan: take · detector: take**

![matches 9](flag_calibration/match_09.png)

**10. USD_JPY bull · 2015-07-13 17:00 UTC · Euan: take · detector: take**

![matches 10](flag_calibration/match_10.png)

### Misses (2 in total, first 2 shown)

**1. USD_JPY bull · 2015-11-25 22:00 UTC · Euan: take · detector: reject**

![misses 1](flag_calibration/miss_01.png)

**2. EUR_USD bear · 2019-07-02 09:00 UTC · Euan: take · detector: reject**

![misses 2](flag_calibration/miss_02.png)

### False alarms (91 in total, first 10 shown)

**1. EUR_USD bear · 2014-03-14 09:00 UTC · Euan: reject · detector: take**

![false alarms 1](flag_calibration/false_alarm_01.png)

**2. USD_JPY bear · 2014-04-07 13:00 UTC · Euan: reject · detector: take**

![false alarms 2](flag_calibration/false_alarm_02.png)

**3. USD_JPY bear · 2014-04-27 21:00 UTC · Euan: reject · detector: take**

![false alarms 3](flag_calibration/false_alarm_03.png)

**4. EUR_USD bear · 2014-05-12 01:00 UTC · Euan: reject · detector: take**

![false alarms 4](flag_calibration/false_alarm_04.png)

**5. USD_JPY bear · 2014-05-15 01:00 UTC · Euan: reject · detector: take**

![false alarms 5](flag_calibration/false_alarm_05.png)

**6. GBP_USD bear · 2014-05-26 01:00 UTC · Euan: reject · detector: take**

![false alarms 6](flag_calibration/false_alarm_06.png)

**7. USD_JPY bull · 2014-07-15 01:00 UTC · Euan: reject · detector: take**

![false alarms 7](flag_calibration/false_alarm_07.png)

**8. EUR_USD bear · 2014-08-06 01:00 UTC · Euan: reject · detector: take**

![false alarms 8](flag_calibration/false_alarm_08.png)

**9. GBP_USD bear · 2014-08-06 21:00 UTC · Euan: reject · detector: take**

![false alarms 9](flag_calibration/false_alarm_09.png)

**10. USD_JPY bull · 2014-09-03 01:00 UTC · Euan: reject · detector: take**

![false alarms 10](flag_calibration/false_alarm_10.png)

## Where this leaves phase 2

Tuning shape thresholds against these answers does not produce a detector worth backtesting, whether it is fitted to everything or to one direction at a time. The direction question is settled — bear flags genuinely look worse to Euan — and settling it did not rescue the fit, because the problem is not that the two directions were mixed. The problem is that these 156 answers do not contain enough signal, about shape, for 405 combinations to find.

What would change that, in the order I would do it:

1. **Use the tick boxes.** The level break and the retest are the parts of the playbook's flag this report could not test at all, because no box was ticked on any of the 200. A second pass over the same charts, ticking them, costs an evening and would say whether those three features are what separates a take from a reject. If they are, they belong in the detector as requirements rather than as options a grid search may switch on.
2. **Label more bulls.** Bull flags are the half he actually trades, and 70 answers, 49 of them in the tuning half, is thin: on that much data a search of 405 combinations needs to reach about +0.37 before it means anything. The finder turned up 603 bull candidates in these years and only 100 were sampled, so there are 503 more to label without touching a new year.
3. **Leave the bears.** Eight takes out of 86 is not a setup he trades; it is a setup he avoids. Phase 2 should either drop the short side or find out what the eight have in common, and eight is too few for the second.
4. **Only then tune.** With a feature that separates the two answers, the same grid, the same date split and the same reshuffle test will mean something. None of this should reach a backtest until one of them clears its bar.

