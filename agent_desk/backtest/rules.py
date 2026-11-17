"""The three playbook setups as deterministic rules, plus the "do not trade" filters and a
mechanical conviction score. No LLM: every decision is a function of completed bars.

The daily picture comes from `features.timeframe_features`, the same code the live Technical
agent reads, so the backtest sees exactly what the desk sees. The 4 hour trigger logic is
written out here because the playbook describes it in words the agent interprets; these are
the strictest literal readings of those words:

- pin_bar_rejection: the last completed daily candle is a pin bar whose wick reaches a key level
  (previous day high/low, a recent daily swing, or the 20 day range edge). Then, within the next
  `trigger_window` 4 hour bars, a 4 hour close beyond the most recent minor 4 hour swing in the
  pin's direction. Stop beyond the wick plus `atr_buffer` x daily ATR, target at the next opposing
  daily level.
- fakeout: a 4 hour bar trades through a daily level, and within `fakeout_window` bars a 4 hour
  bar closes back on the original side. Trade back the other way; stop beyond the fakeout extreme
  plus the buffer; target the opposite side of the 20 day range (or the next daily level beyond).
- trend_continuation: daily trend up (HH + HL) or down (LH + LL); the last `consolidation_bars`
  4 hour bars overlap heavily; a 4 hour close breaks the previous 4 hour swing in the trend's
  direction; a later bar comes back to the broken level, holds it and closes beyond it. Stop below
  the retest low (above the retest high), target the next daily level, at least 2R.

Do not trade: daily chop (EMA 20/50 flat or tangled, or heavily overlapping daily candles), price
more than `extended_atr` x ATR from the 20 EMA, a stop wider than the risk engine's maximum, no
London or New York session open, Friday after 16:00 UK, reward to risk below the minimum.

Conviction (playbook guide): 0.85 for a clean signal with the trend at a well defined level; minus
0.2 when counter trend, minus 0.1 when the level is less clean. Below 0.6 the view is neutral.
"""

from __future__ import annotations

from bisect import bisect_right
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from agent_desk import features as feat
from agent_desk.config import FeatureSettings
from agent_desk.schemas import Candle, Setup, Side

UK = ZoneInfo("Europe/London")
DAILY_HISTORY = 250  # daily bars the live desk is given
H4_SWING_BARS = 40


@dataclass(frozen=True)
class RuleParams:
    wick_ratio: float = 2 / 3           # pin bar: wick as a share of the candle's range
    atr_buffer: float = 0.2             # stop buffer beyond the wick / fakeout extreme, in daily ATR
    max_stop_atr: float = 1.5           # playbook: no stop wider than this x daily ATR
    min_rr: float = 2.0                 # minimum reward to risk
    level_tolerance_atr: float = 0.3    # how close a wick must come to a level to count as "at" it
    clean_level_atr: float = 0.15       # closer than this is a clean level; further costs conviction
    trigger_window: int = 18            # 4 hour bars a pin bar waits for its trigger (three days)
    fakeout_window: int = 3             # 4 hour bars for price to close back inside after a break
    consolidation_bars: int = 6         # 4 hour bars that must overlap before a continuation break
    consolidation_overlap: float = 0.5  # average overlap ratio that counts as consolidation
    retest_window: int = 6              # 4 hour bars allowed for the retest after the break
    retest_tolerance_atr: float = 0.15  # how close the retest must come to the broken level
    extended_atr: float = 2.0           # do not trade further than this from the 20 EMA
    chop_overlap: float = 0.7           # daily overlap ratio that counts as chop
    min_conviction: float = 0.6         # below this the answer is neutral
    counter_trend_penalty: float = 0.2
    unclean_level_penalty: float = 0.1


@dataclass(frozen=True)
class Signal:
    """A trade the rules want, decided on the close of the 4 hour bar at `time`. Entry is the next bar's open."""

    instrument: str
    setup: Setup
    side: Side
    time: datetime
    stop: float
    target: float
    conviction: float
    daily_atr: float
    counter_trend: bool
    note: str = ""
    variant: str = ""                  # which pre-registered variant produced it, for attribution
    target_r: float | None = None      # when set, the target is this many R from the actual entry price
    max_hold_days: int | None = None   # trading days before the position is closed at that day's close
    entry_session: str = "trading"     # "trading" = London or New York; "london" = the London open only


# ---------------------------------------------------------------- daily picture


@dataclass
class DailyView:
    """What the rules know at the close of a daily bar. Built from completed daily bars only."""

    time: datetime
    features: dict[str, Any]
    atr: float
    trend: str
    chop: bool
    extended: bool
    levels: list[float]          # every key level: range edges, recent swings, previous day high and low
    range_high: float
    range_low: float
    swing_highs: list[float]
    swing_lows: list[float]
    prev_high: float
    prev_low: float
    pin: str | None              # bullish / bearish pin bar on the last completed daily candle
    pin_extreme: float | None


def daily_view(daily: list[Candle], params: RuleParams, settings: FeatureSettings | None = None,
               instrument: str = "EUR_USD") -> DailyView | None:
    """The daily picture at the close of `daily[-1]`, from the same feature code the live desk uses."""
    fs = (settings or FeatureSettings()).model_copy(update={"pin_bar_wick_ratio": params.wick_ratio, "pin_bar_lookback": 1})
    window = daily[-DAILY_HISTORY:]
    f = feat.timeframe_features(instrument, window, params=fs)  # the instrument only sets price rounding
    if "error" in f or not f["atr"] or f["ema_state"] is None:
        return None
    last, prev = window[-1], window[-2]
    es = f["ema_state"]
    chop = es["tangled"] or (es["ema20_flat"] and es["ema50_flat"]) or (
        f["range_state"]["overlap_ratio"] is not None and f["range_state"]["overlap_ratio"] >= params.chop_overlap)
    pins = f["recent_pin_bars"]
    pin = pins[-1]["direction"] if pins else None
    lv = f["levels"]
    levels = [lv["range_high"], lv["range_low"], *lv["swing_highs"], *lv["swing_lows"], prev.high, prev.low]
    return DailyView(
        time=last.time, features=f, atr=f["atr"], trend=f["trend"], chop=bool(chop),
        extended=abs(f["dist_from_ema20_atr"] or 0) > params.extended_atr,
        levels=sorted(set(levels)), range_high=lv["range_high"], range_low=lv["range_low"],
        swing_highs=lv["swing_highs"], swing_lows=lv["swing_lows"], prev_high=prev.high, prev_low=prev.low,
        pin=pin, pin_extreme=(last.low if pin == "bullish" else last.high) if pin else None,
    )


def nearest_level(levels: list[float], price: float, above: bool) -> float | None:
    cands = [x for x in levels if (x > price if above else x < price)]
    return (min if above else max)(cands) if cands else None


def session_ok(when: datetime) -> bool:
    """London or New York open, and not Friday after 16:00 UK."""
    sessions = feat.active_sessions(when)
    if not ({"london", "new_york"} & set(sessions)):
        return False
    uk = when.astimezone(UK)
    return not (uk.weekday() == 4 and uk.hour >= 16)


# ---------------------------------------------------------------- per pair state machine


@dataclass
class _Pending:
    kind: str
    side: Side
    born: int                       # index of the 4 hour bar it started on
    level: float                    # the level that matters (pin wick, broken level)
    extreme: float = 0.0            # fakeout: furthest price past the level
    stage: str = "wait"             # continuation: wait -> broken
    broke_at: int = -1
    consolidation_low: float = 0.0
    consolidation_high: float = 0.0
    clean: bool = True


class PairRules:
    """Feeds 4 hour bars in order and emits a Signal when a setup triggers. Nothing it holds looks forward."""

    def __init__(self, instrument: str, daily: list[Candle], params: RuleParams | None = None,
                 feature_settings: FeatureSettings | None = None):
        self.instrument = instrument
        self.p = params or RuleParams()
        self.fs = feature_settings
        self.daily = sorted((c for c in daily if c.complete), key=lambda c: c.time)
        self._daily_times = [c.time for c in self.daily]
        self._view_for: int = -1
        self.view: DailyView | None = None
        self.h4: list[Candle] = []
        self.pending: list[_Pending] = []
        self.signals: list[Signal] = []
        self._seen_daily_pin: datetime | None = None

    def _daily_index(self, when: datetime) -> int:
        """Index of the last daily bar that has closed by `when` (a daily bar lasts about a day)."""
        return bisect_right(self._daily_times, when - timedelta(hours=20)) - 1

    def _refresh_view(self, when: datetime) -> None:
        i = self._daily_index(when)
        if i != self._view_for:
            self._view_for = i
            self.view = daily_view(self.daily[: i + 1], self.p, self.fs, self.instrument) if i >= 30 else None
            if self.view and self.view.pin and self.view.time != self._seen_daily_pin:
                self._seen_daily_pin = self.view.time
                side = Side.LONG if self.view.pin == "bullish" else Side.SHORT
                lvl_dist = min(abs(self.view.pin_extreme - x) for x in self.view.levels)
                if lvl_dist <= self.p.level_tolerance_atr * self.view.atr:
                    self.pending.append(_Pending("pin", side, len(self.h4), self.view.pin_extreme,
                                                 clean=lvl_dist <= self.p.clean_level_atr * self.view.atr))

    def feed(self, bar: Candle) -> Signal | None:
        """Add one completed 4 hour bar. Returns the signal decided on this bar's close, if any."""
        if not bar.complete:
            return None
        self._refresh_view(bar.time)
        self.h4.append(bar)
        i = len(self.h4) - 1
        v = self.view
        if v is None:
            return None
        signal = self._pin(i, v) or self._fakeout(i, v) or self._continuation(i, v)
        if signal is not None:
            self.signals.append(signal)
            self.pending.clear()  # one idea at a time per pair, as on the desk
        return signal

    # ---------------------------------------------------------- helpers

    def _minor_swings(self) -> tuple[float | None, float | None]:
        """Most recent confirmed minor 4 hour swing high and low before the current bar."""
        window = self.h4[-H4_SWING_BARS:]
        swings = feat.swing_points(window)
        highs = [s.price for s in swings if s.kind == "high"]
        lows = [s.price for s in swings if s.kind == "low"]
        return (highs[-1] if highs else None), (lows[-1] if lows else None)

    def _make(self, i: int, v: DailyView, setup: Setup, side: Side, stop: float, target: float | None,
              clean: bool, note: str) -> Signal | None:
        bar = self.h4[i]
        if v.chop or v.extended:
            return None
        entry = bar.close  # the next open is unknown yet; the close is the best estimate for the R:R check
        risk = abs(entry - stop)
        if risk <= 0 or risk > self.p.max_stop_atr * v.atr * (1 + 1e-9):
            return None
        if target is None:
            return None
        reward = (target - entry) if side is Side.LONG else (entry - target)
        if reward < self.p.min_rr * risk:
            if setup is Setup.TREND_CONTINUATION:  # "next daily level, minimum 2R": stretch to 2R
                target = entry + side.sign * self.p.min_rr * risk
            else:
                return None
        counter = (v.trend == "down" and side is Side.LONG) or (v.trend == "up" and side is Side.SHORT)
        conviction = 0.85 - (self.p.counter_trend_penalty if counter else 0) - (0 if clean else self.p.unclean_level_penalty)
        if conviction < self.p.min_conviction:
            return None
        return Signal(self.instrument, setup, side, bar.time, stop, target, round(conviction, 2), v.atr, counter, note)

    # ---------------------------------------------------------- setup 1

    def _pin(self, i: int, v: DailyView) -> Signal | None:
        for pend in [x for x in self.pending if x.kind == "pin"]:
            if i - pend.born >= self.p.trigger_window:
                self.pending.remove(pend)
                continue
            bar = self.h4[i]
            hi, lo = self._minor_swings()
            if pend.side is Side.LONG and hi is not None and bar.close > hi:
                stop = pend.level - self.p.atr_buffer * v.atr
                target = nearest_level(v.swing_highs + [v.range_high], bar.close, above=True)
                return self._make(i, v, Setup.PIN_BAR_REJECTION, Side.LONG, stop, target, pend.clean, "pin + H4 break up")
            if pend.side is Side.SHORT and lo is not None and bar.close < lo:
                stop = pend.level + self.p.atr_buffer * v.atr
                target = nearest_level(v.swing_lows + [v.range_low], bar.close, above=False)
                return self._make(i, v, Setup.PIN_BAR_REJECTION, Side.SHORT, stop, target, pend.clean, "pin + H4 break down")
        return None

    # ---------------------------------------------------------- setup 2

    def _fakeout(self, i: int, v: DailyView) -> Signal | None:
        bar, prev = self.h4[i], self.h4[i - 1] if i else None
        if prev is None:
            return None
        # keep watching levels already broken
        for pend in [x for x in self.pending if x.kind == "fakeout"]:
            if i - pend.born > self.p.fakeout_window:
                self.pending.remove(pend)
                continue
            if pend.side is Side.SHORT:  # broke above a level; a close back below it is the fakeout
                pend.extreme = max(pend.extreme, bar.high)
                if bar.close < pend.level:
                    stop = pend.extreme + self.p.atr_buffer * v.atr
                    target = v.range_low if v.range_low < bar.close else nearest_level(v.levels, bar.close, above=False)
                    self.pending.remove(pend)
                    return self._make(i, v, Setup.FAKEOUT, Side.SHORT, stop, target, pend.clean, f"fakeout above {pend.level}")
            else:
                pend.extreme = min(pend.extreme, bar.low)
                if bar.close > pend.level:
                    stop = pend.extreme - self.p.atr_buffer * v.atr
                    target = v.range_high if v.range_high > bar.close else nearest_level(v.levels, bar.close, above=True)
                    self.pending.remove(pend)
                    return self._make(i, v, Setup.FAKEOUT, Side.LONG, stop, target, pend.clean, f"fakeout below {pend.level}")
        # new breaks: this bar traded through a level the previous bar closed inside of
        major = {v.range_high, v.range_low}
        for level in v.levels:
            if prev.close < level <= bar.high and bar.close > level:   # broke up, still above: may fail
                self.pending.append(_Pending("fakeout", Side.SHORT, i, level, extreme=bar.high, clean=level in major))
            elif prev.close > level >= bar.low and bar.close < level:
                self.pending.append(_Pending("fakeout", Side.LONG, i, level, extreme=bar.low, clean=level in major))
        return None

    # ---------------------------------------------------------- setup 3

    def _continuation(self, i: int, v: DailyView) -> Signal | None:
        if v.trend not in ("up", "down") or i < self.p.consolidation_bars + 3:
            return None
        bar = self.h4[i]
        side = Side.LONG if v.trend == "up" else Side.SHORT
        for pend in [x for x in self.pending if x.kind == "cont"]:
            if i - pend.broke_at > self.p.retest_window:
                self.pending.remove(pend)
                continue
            tol = self.p.retest_tolerance_atr * v.atr
            if side is Side.LONG and bar.low <= pend.level + tol and bar.close > pend.level and bar.low > pend.consolidation_low:
                stop = bar.low
                target = nearest_level(v.swing_highs + [v.range_high], bar.close, above=True) or (bar.close + 2 * abs(bar.close - stop))
                self.pending.remove(pend)
                return self._make(i, v, Setup.TREND_CONTINUATION, Side.LONG, stop, target, True, f"break and retest of {pend.level}")
            if side is Side.SHORT and bar.high >= pend.level - tol and bar.close < pend.level and bar.high < pend.consolidation_high:
                stop = bar.high
                target = nearest_level(v.swing_lows + [v.range_low], bar.close, above=False) or (bar.close - 2 * abs(stop - bar.close))
                self.pending.remove(pend)
                return self._make(i, v, Setup.TREND_CONTINUATION, Side.SHORT, stop, target, True, f"break and retest of {pend.level}")
        if any(x.kind == "cont" for x in self.pending):
            return None
        recent = self.h4[i - self.p.consolidation_bars: i]  # the bars before this one
        overlap = feat.overlap_ratio(recent, self.p.consolidation_bars - 1)
        if overlap is None or overlap < self.p.consolidation_overlap:
            return None
        hi, lo = self._minor_swings()
        if side is Side.LONG and hi is not None and bar.close > hi >= max(c.high for c in recent) - 1e-12:
            self.pending.append(_Pending("cont", side, i, hi, stage="broken", broke_at=i,
                                         consolidation_low=min(c.low for c in recent)))
        elif side is Side.SHORT and lo is not None and bar.close < lo <= min(c.low for c in recent) + 1e-12:
            self.pending.append(_Pending("cont", side, i, lo, stage="broken", broke_at=i,
                                         consolidation_high=max(c.high for c in recent)))
        return None
