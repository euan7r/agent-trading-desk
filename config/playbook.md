# Desk playbook: Euan Roberts

Philosophy: patience over activity. Trade only when the daily chart gives a clear
signal and the 4 hour confirms it. Neutral is the default answer. Aim for one or
two high conviction trades per week across all pairs, not one per pair per day.

## Timeframes
- Bias timeframe: Daily. Daily structure and daily candles set direction.
- Entry timeframe: 4 hour. Entries need a 4H trigger in the direction of the daily signal.

## Sessions
- Sessions traded: London and New York (the desk runs at New York open).
- Sessions avoided: Asia only conditions; Friday after 16:00 UK.

## Setups

### Setup 1: Daily pin bar rejection (pin_bar_rejection)
- Market condition: price at a key level (previous daily swing high/low, previous day high/low,
  or a clear range edge), ideally in the direction of the daily trend.
- Entry trigger: daily candle closes as a pin bar rejecting the level (wick at least 2/3 of the
  candle's range), then the 4H breaks its most recent minor swing in the pin's direction.
- Stop goes: beyond the pin bar's wick, plus 0.2 x daily ATR buffer.
- Target: next opposing daily swing level or key level.
- Minimum reward to risk: 2.0

### Setup 2: Fakeout, failed breakout (fakeout)
- Market condition: a clear level or range edge that price breaks, then fails to hold.
- Entry trigger: price breaks the level, then a 4H candle closes back inside. The breakout was
  the manipulation; trade back the other way, ideally in line with daily trend.
- Stop goes: beyond the fakeout extreme, plus 0.2 x daily ATR buffer.
- Target: opposite side of the range or next key level.
- Minimum reward to risk: 2.0

### Setup 3: Trend continuation break and retest (trend_continuation)
- Market condition: daily structure trending (HH/HL for longs, LH/LL for shorts) with
  consolidation on the 4H.
- Entry trigger: 4H breaks the previous swing high (low for shorts) out of the consolidation,
  and the retest of the broken level holds.
- Stop goes: below the retest low or the consolidation low (above, for shorts).
- Target: next daily key level, minimum 2R.
- Minimum reward to risk: 2.0

## Do not trade when
- The daily is choppy with no direction: overlapping candles, price inside the previous day's
  range, EMA 20 and 50 flat or tangled. This is the most important rule.
- Price is extended more than 2 x daily ATR from the 20 EMA.
- The setup needs a stop wider than 1.5 x daily ATR.
- Against daily structure, unless it is Setup 1 or 2 at a major level.
- There is no clean setup. Answer neutral. Forcing a trade is the failure mode.

## Conviction guide
- 0.8 and above: clean daily signal, 4H trigger, with the daily trend, at a well defined level.
- 0.6 to 0.8: daily signal and 4H trigger present, but one element missing (counter trend,
  level less clean, or trigger not fully formed).
- Below 0.6: no clean daily signal. Answer neutral.
