"""The strict 4H flag detector: pole, flag, trigger, level break, retest and pin.

Everything here reads completed bars up to and including the trigger bar and nothing
after it. Swing levels are taken from candles that closed *before* the pole began, so a
level is only ever one the market had already drawn.

The thresholds in `Params` are the only things tuned, and they are tuned against Euan's
Take and Reject answers alone (`agent_desk/flags/tune.py`). No trade outcome is read.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone

from agent_desk.features import pin_bar, swing_points, true_ranges
from agent_desk.flags.candidates import BEAR, BULL, atr_series
from agent_desk.schemas import Candle

SWING_SIDE_BARS = 2  # a pivot needs this many bars either side, so it is blind for 2 bars
PIN_WICK_RATIO = 0.5  # a trigger bar whose wick is at least half its range, the right way round

REQUIREMENTS = ("break", "retest", "pin")


@dataclass(frozen=True)
class Params:
    """Every threshold the detector has. These are what tuning moves; nothing else."""

    min_pole_atr: float = 2.0
    min_pole_efficiency: float = 0.6
    min_pole_bars: int = 3
    max_pole_bars: int = 10
    min_flag_bars: int = 3
    max_flag_bars: int = 12
    max_flag_range: float = 0.60
    min_retrace: float = 0.0
    max_retrace: float = 0.55
    max_extension: float = 0.25
    break_atr: float = 0.0  # how far beyond the level the pole must close
    retest_atr: float = 0.50  # how near the level the flag must come back
    require: tuple[str, ...] = ()  # any of "break", "retest", "pin"

    def label(self) -> str:
        need = "+".join(self.require) if self.require else "shape only"
        return (f"pole>={self.min_pole_atr}ATR eff>={self.min_pole_efficiency} "
                f"flag<={self.max_flag_range} retrace<={self.max_retrace} [{need}]")


@dataclass(frozen=True)
class Detection:
    """What the detector saw at the trigger bar. `taken` applies the requirements."""

    direction: str
    pole_start: int
    pole_end: int
    pole_bars: int
    flag_bars: int
    pole_atr: float
    retrace: float
    broke_level: bool
    level: float | None
    retest: bool
    pin: bool
    taken: bool


def as_candles(window: list[list[float]], trigger_time: datetime | None = None) -> list[Candle]:
    """A stored window (open, high, low, close rows) as candles, newest last.

    The times are only there because `Candle` has the field; nothing in the detector reads
    the spacing between them, so they are laid out four hours apart back from the trigger.
    """
    end = trigger_time or datetime(2000, 1, 1, tzinfo=timezone.utc)
    n = len(window)
    return [Candle(time=end - timedelta(hours=4 * (n - 1 - i)), open=row[0], high=row[1], low=row[2], close=row[3])
            for i, row in enumerate(window)]


def _levels_before(candles: list[Candle], pole_start: int, kind: str) -> list[float]:
    """Swing levels the market had already drawn before the pole began."""
    visible = candles[: pole_start + 1]
    if len(visible) < 2 * SWING_SIDE_BARS + 1:
        return []
    return [s.price for s in swing_points(visible, SWING_SIDE_BARS, SWING_SIDE_BARS) if s.kind == kind]


def _level_broken(candles: list[Candle], pole_start: int, pole_end: int, direction: str,
                  atr_value: float, break_atr: float) -> float | None:
    """The level the pole closed through, if it closed through one: the nearest it cleared."""
    close = candles[pole_end].close
    start = candles[pole_start].open
    margin = break_atr * atr_value
    if direction == BULL:
        cleared = [p for p in _levels_before(candles, pole_start, "high") if start <= p <= close - margin]
        return max(cleared) if cleared else None
    cleared = [p for p in _levels_before(candles, pole_start, "low") if close + margin <= p <= start]
    return min(cleared) if cleared else None


def _retested(candles: list[Candle], flag_start: int, trigger: int, direction: str, level: float,
              atr_value: float, retest_atr: float) -> bool:
    """The flag came back to the broken level and still closed on the far side of it."""
    near = retest_atr * atr_value
    flag = candles[flag_start : trigger + 1]
    if direction == BULL:
        return min(c.low for c in flag) <= level + near and candles[trigger].close > level
    return max(c.high for c in flag) >= level - near and candles[trigger].close < level


def detect(candles: list[Candle], trigger: int, direction: str, params: Params = Params(),
           atrs: list[float | None] | None = None) -> Detection | None:
    """The flag ending at bar `trigger`, or None. Reads no bar after `trigger`."""
    if direction not in (BULL, BEAR):
        raise ValueError(f"unknown direction {direction!r}")
    atrs = atrs if atrs is not None else atr_series(candles[: trigger + 1])
    sign = 1 if direction == BULL else -1

    for f in range(params.min_flag_bars, params.max_flag_bars + 1):
        pole_end = trigger - f
        if pole_end < 1:
            break
        flag_start = trigger - f + 1
        high = max(c.high for c in candles[flag_start : trigger + 1])
        low = min(c.low for c in candles[flag_start : trigger + 1])
        fallback: Detection | None = None
        for p in range(params.min_pole_bars, params.max_pole_bars + 1):
            pole_start = pole_end - p + 1
            if pole_start < 1:
                break
            atr_value = atrs[pole_start] if pole_start < len(atrs) else None
            if not atr_value:
                continue
            start, end = candles[pole_start].open, candles[pole_end].close
            height = sign * (end - start)
            if height <= 0 or height < params.min_pole_atr * atr_value:
                continue
            travel = sum(c.high - c.low for c in candles[pole_start : pole_end + 1])
            if travel <= 0 or height / travel < params.min_pole_efficiency:
                continue
            if high - low > params.max_flag_range * height:
                continue
            retrace = (end - low) / height if direction == BULL else (high - end) / height
            extension = (high - end) / height if direction == BULL else (end - low) / height
            if not (params.min_retrace <= retrace <= params.max_retrace) or extension > params.max_extension:
                continue

            level = _level_broken(candles, pole_start, pole_end, direction, atr_value, params.break_atr)
            retest = bool(level is not None and _retested(candles, flag_start, trigger, direction, level,
                                                          atr_value, params.retest_atr))
            pin = pin_bar(candles[trigger], PIN_WICK_RATIO) == ("bullish" if direction == BULL else "bearish")
            found = {"break": level is not None, "retest": retest, "pin": pin}
            seen = Detection(direction=direction, pole_start=pole_start, pole_end=pole_end, pole_bars=p,
                             flag_bars=f, pole_atr=round(height / atr_value, 2), retrace=round(retrace, 3),
                             broke_level=level is not None, level=level, retest=retest, pin=pin,
                             taken=all(found[r] for r in params.require))
            if level is not None:
                return seen  # a pole that cleared a level describes the move better than a shorter one
            fallback = fallback or seen
        if fallback is not None:
            return fallback
    return None


def takes(candles: list[Candle], trigger: int, direction: str, params: Params = Params()) -> bool:
    """Would the detector take this one? The single answer that is compared with Euan's."""
    found = detect(candles, trigger, direction, params)
    return bool(found and found.taken)


def with_requirements(params: Params, require: tuple[str, ...]) -> Params:
    return replace(params, require=require)


__all__ = ["Detection", "Params", "REQUIREMENTS", "as_candles", "detect", "takes", "true_ranges",
           "with_requirements"]
