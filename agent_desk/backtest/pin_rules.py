"""A deliberately simple daily pin bar strategy, as four pre-registered variants.

This is a study, not the desk's playbook. Stage A read the playbook's pin bar rule literally and it
almost never triggered; this strips the idea back to its simplest form and asks whether a daily pin
bar is worth anything at all, before any filter is layered on.

The pin (common to every variant), on the daily candle that closes at 17:00 New York:
- one wick is at least `wick_ratio` (2/3) of the candle's whole range, and
- the close is in the opposite third of the range.
A long lower wick is bullish (buy); a long upper wick is bearish (sell).

Then one of four filters, fixed in advance and all reported:
- A: any pin. The baseline.
- B: the wick swept the previous day's extreme (low for a bullish pin, high for a bearish one) and
     the candle closed back inside the previous day's range.
- C: the pin points the same way as the slope of the daily EMA 50.
- D: the wick reaches a daily swing level from the last 60 days, within `level_atr` x daily ATR of
     it or through it, and the candle closes back on the right side of it. A swing low is a daily
     low lower than the three candles either side; a swing high is the mirror. Only candles that
     have already closed can confirm a swing, so the three candles after it must exist: a swing is
     never visible until three days later.

Entry is the next London 4 hour open after the pin closes. The stop sits beyond the wick extreme by
the spread at the pin's close, and the target is a fixed R multiple of the realised entry to stop
distance, optionally with a maximum hold in trading days. Everything else, costs, sizing, the hard
risk checks, comes from the engine, which is the live desk's own code.
"""

from __future__ import annotations

from bisect import bisect_right
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal

from agent_desk import features as feat
from agent_desk.backtest.rules import Signal
from agent_desk.schemas import Candle, Setup, Side

VARIANTS = ("A", "B", "C", "D")
VARIANT_NAMES = {
    "A": "A: any pin (baseline)",
    "B": "B: swept the previous day's extreme and closed back inside",
    "C": "C: with the daily EMA 50 slope",
    "D": "D: at a daily swing level from the last 60 days",
}
SWING_SIDE_BARS = 3     # a swing needs this many lower highs / higher lows either side
SWING_LOOKBACK = 60     # daily candles searched for swing levels
ATR_PERIOD = 14
EMA_SLOW = 50
EMA_SLOPE_BARS = 5
MIN_DAILY_HISTORY = 60  # enough for the ATR, the EMA 50 and the swing lookback


@dataclass(frozen=True)
class PinParams:
    wick_ratio: float = 2 / 3       # wick as a share of the candle's whole range
    level_atr: float = 0.25         # variant D: how close the wick must come to the swing level
    target_r: float = 4.0           # take profit, in R
    max_hold_days: int | None = None  # None = no time stop
    swing_lookback: int = SWING_LOOKBACK
    swing_side_bars: int = SWING_SIDE_BARS


@dataclass(frozen=True)
class Pin:
    """A daily pin bar: which way it points, and the wick that defines the stop."""

    direction: Side
    extreme: float      # the far end of the long wick
    wick_ratio: float
    close: float


def pin_bar(candle: Candle, wick_ratio: float = 2 / 3) -> Pin | None:
    """A pin bar with the close in the opposite third of the range, or None.

    Both wicks can only reach 2/3 together when the body is tiny, so the longer one decides.
    """
    rng = candle.high - candle.low
    if rng <= 0:
        return None
    top, bottom = max(candle.open, candle.close), min(candle.open, candle.close)
    lower, upper = (bottom - candle.low) / rng, (candle.high - top) / rng
    third = rng / 3
    if lower >= upper and lower >= wick_ratio - 1e-12 and candle.close >= candle.high - third:
        return Pin(Side.LONG, candle.low, lower, candle.close)
    if upper > lower and upper >= wick_ratio - 1e-12 and candle.close <= candle.low + third:
        return Pin(Side.SHORT, candle.high, upper, candle.close)
    return None


def swing_levels(candles: list[Candle], kind: Literal["high", "low"], side_bars: int = SWING_SIDE_BARS) -> list[float]:
    """Confirmed daily swing highs or lows in `candles`, using only candles that have closed.

    A swing needs `side_bars` candles on each side, so the last `side_bars` candles can never hold one.
    """
    out = []
    for i in range(side_bars, len(candles) - side_bars):
        c = candles[i]
        before, after = candles[i - side_bars:i], candles[i + 1:i + 1 + side_bars]
        if kind == "high" and all(c.high > x.high for x in before) and all(c.high >= x.high for x in after):
            out.append(c.high)
        if kind == "low" and all(c.low < x.low for x in before) and all(c.low <= x.low for x in after):
            out.append(c.low)
    return out


# ---------------------------------------------------------------- the variant filters


def passes_a(pin: Pin, history: list[Candle], params: PinParams) -> bool:
    return True


def passes_b(pin: Pin, history: list[Candle], params: PinParams) -> bool:
    """The wick swept the previous day's extreme and the candle closed back inside its range."""
    candle, prev = history[-1], history[-2]
    if pin.direction is Side.LONG:
        return candle.low < prev.low and candle.close > prev.low
    return candle.high > prev.high and candle.close < prev.high


def passes_c(pin: Pin, history: list[Candle], params: PinParams) -> bool:
    """The pin points the same way as the daily EMA 50 slope over the last `EMA_SLOPE_BARS` bars."""
    series = feat.ema_series([c.close for c in history], EMA_SLOW)
    if len(series) <= EMA_SLOPE_BARS:
        return False
    slope = series[-1] - series[-1 - EMA_SLOPE_BARS]
    return slope > 0 if pin.direction is Side.LONG else slope < 0


def passes_d(pin: Pin, history: list[Candle], params: PinParams) -> bool:
    """The wick reached a confirmed daily swing level and the candle closed back on the right side."""
    atr = feat.atr(history, ATR_PERIOD)
    if not atr:
        return False
    window = history[-params.swing_lookback - 1:-1]  # the pin candle itself cannot be its own level
    tolerance = params.level_atr * atr
    if pin.direction is Side.LONG:
        return any(pin.extreme <= level + tolerance and pin.close > level
                   for level in swing_levels(window, "low", params.swing_side_bars))
    return any(pin.extreme >= level - tolerance and pin.close < level
               for level in swing_levels(window, "high", params.swing_side_bars))


FILTERS = {"A": passes_a, "B": passes_b, "C": passes_c, "D": passes_d}


def passes(variant: str, pin: Pin, history: list[Candle], params: PinParams) -> bool:
    """Does this pin survive the variant's filter? `history` ends with the pin's own candle."""
    return FILTERS[variant](pin, history, params)


# ---------------------------------------------------------------- the rules object the engine drives


class SimplePinRules:
    """Emits one signal per qualifying daily pin, on the first 4 hour bar after that daily close.

    The engine feeds 4 hour bars in order. Each one only ever sees daily candles that had already
    closed by then, so nothing here can look forward.
    """

    def __init__(self, instrument: str, daily: list[Candle], variant: str = "A", params: PinParams | None = None,
                 spreads: dict[datetime, float] | None = None):
        self.instrument = instrument
        self.variant = variant
        self.p = params or PinParams()
        self.daily = sorted((c for c in daily if c.complete), key=lambda c: c.time)
        self._times = [c.time for c in self.daily]
        self.spreads = spreads or {}
        self._last_seen = -1
        self.signals: list[Signal] = []

    def _closed_by(self, when: datetime) -> int:
        """Index of the last daily candle that had closed by `when` (a daily candle spans about a day)."""
        return bisect_right(self._times, when - timedelta(hours=20)) - 1

    def feed(self, bar: Candle) -> Signal | None:
        if not bar.complete:
            return None
        i = self._closed_by(bar.time)
        if i <= self._last_seen or i < MIN_DAILY_HISTORY:
            return None
        self._last_seen = i
        history = self.daily[: i + 1]
        candle = history[-1]
        pin = pin_bar(candle, self.p.wick_ratio)
        if pin is None or not passes(self.variant, pin, history, self.p):
            return None
        atr = feat.atr(history, ATR_PERIOD)
        spread = self.spreads.get(candle.time, 0.0)
        stop = pin.extreme - spread if pin.direction is Side.LONG else pin.extreme + spread
        signal = Signal(
            instrument=self.instrument, setup=Setup.PIN_BAR_SIMPLE, side=pin.direction, time=bar.time,
            stop=stop, target=0.0,  # the engine fills this in from target_r once the entry is known
            conviction=1.0,         # this study does not scale size by conviction
            daily_atr=atr or 0.0, counter_trend=False,
            note=f"{self.variant}: wick {pin.wick_ratio:.2f} of range, daily close {candle.time:%Y-%m-%d}",
            variant=self.variant, target_r=self.p.target_r, max_hold_days=self.p.max_hold_days,
            entry_session="london",
        )
        self.signals.append(signal)
        return signal


def rules_factory(variant: str, params: PinParams, spreads: dict[str, dict[datetime, float]] | None = None):
    """A factory `run_backtest` can use to build one SimplePinRules per pair."""
    def make(pair: str, mids: list[Candle]) -> SimplePinRules:
        return SimplePinRules(pair, mids, variant, params, (spreads or {}).get(pair))
    return make
