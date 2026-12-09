# New York session flag — pre-registered setup specification

Written 2026-12-09 from Euan's description, **before the session breakdown of the existing trades was
looked at**. That ordering is the point: he named New York before any numbers were on the table, so
this is one stated hypothesis and not a session picked because it looked best.

Fixed in advance, as with `setup_break_and_reclaim.md`. Nothing here changes because of a result.

## The hypothesis

Five studies have tested candle shape and found nothing. This tests *when* instead. New York is
where the US data lands, where the London overlap puts the most liquidity in the book, and where
Euan says he sees these setups. If the flag means anything anywhere, it should mean more there.

## The setup

Long only.

1. **The range.** The previous session's high and low. Sessions are Asia, London and New York as
   `agent_desk/features.py` defines them; the previous session is the most recent one that had
   closed before the current bar.
2. **The break.** A 4H candle closes above the previous session's high.
3. **The flag.** A consolidation after that break, by the detector already fitted in phase 1 and
   unchanged here: pole at least 2.0 ATR with efficiency 0.6, flag no wider than 0.60 of the pole
   and giving back at most 0.55 of it, with a pin on the trigger bar. These thresholds are not
   retuned; retuning needs the labels, not the P&L.
4. **The session.** The bar that completes the flag must fall inside the New York session. This is
   the only new condition, and it is the whole hypothesis.
5. **Entry** at the next 4 hour open, at the ask, plus the engine's slippage.
6. **Stop** below the previous session's low, minus 0.1 × daily ATR. The other end of the range he
   named, which also gives the wide stop he has asked for throughout. Trades the 1.5 × daily ATR
   hard check refuses are counted and reported rather than quietly dropped.
7. **Target** a fixed 3R from the realised entry, 4R reported as sensitivity.
8. **Exit** stop or target only. No exit at the session's end, as Euan specified.
9. **Size** 0.5% per trade, fixed, through `size_for_risk` with every check in `risk.py`.

## Universe and periods

The 28 major and cross pairs, in sample 2014-2020, walk forward 2021-2023, holdout 2024+ sealed.

## Pre-registered alternatives

Reported in full, never used to pick a winner:

- target 3R (primary) and 4R;
- **London and Asia run alongside New York.** New York is the hypothesis; the other two are run so
  that the comparison is honest. Three sessions tested means roughly one in seven chances of a
  nominally significant result on noise alone, and the report says so. A good New York number with
  London and Asia equally good is a different story from New York alone, and we should be able to
  tell them apart.
- the same rules with **no session condition**, which is the control: it says whether the session
  added anything or whether we have rediscovered the flag study.

## What is already known, so it cannot be claimed as new

The same flag detector, with no session condition, was run on three pairs in
`reports/backtest_flag.md`: +0.09R walk forward over 66 trades, beaten by random entries in 15 of 20
runs. This study changes the universe to 28 pairs, the level to the previous session's range, the
stop to the far side of that range, and adds the session filter. If it comes out positive, the
control run above is what says which of those four changes did it.

---

## Amendment, 2026-12-09: the same study on hourly bars

Added after the 4 hour results were seen, and the reason matters. It is **not** that a number looked
promising — every one of the sixteen cells came back as noise, New York included. It is that the 4
hour run could not answer the question it was asked about Asia.

The 4 hour grid is aligned to the New York close, so a bar closing inside Tokyo hours also sits
inside the late European afternoon for part of the year. The Asia row in the 4 hour report is
therefore "a bar that closed while Tokyo happened to be open", not a session study. Hourly bars
close every hour and fall cleanly inside one session, so they can answer it.

Everything else is held still: the same shape thresholds, the same previous-session range, the same
stop below that range's low, 3R, long only, 0.5% fixed, 28 pairs, the same two periods, the holdout
sealed.

**One thing changes meaning and must not be glossed over.** The shape thresholds were fitted in
phase 1 against windows of 80 *4 hour* bars. Applied to 80 *hourly* bars they describe a pole and a
flag that take a fifth as long, measured against an hourly ATR. They are the same numbers on a
different animal. This run is therefore not "the fitted detector on a faster clock" but a fresh
hypothesis that happens to reuse those numbers, and it gets no credit from the phase 1 fitting.

The control with no session condition is run here too, for the same reason as before: it is the only
thing that says whether the session did anything or whether the timeframe did.
