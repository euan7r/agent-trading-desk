"""The strict 4H flag detector: pole, flag, trigger, level break, retest and pin.

Everything here reads completed bars up to and including the trigger bar and nothing
after it. Swing levels are taken from candles that closed *before* the pole began, so a
level is only ever one the market had already drawn.

The thresholds in `Params` are the only things tuned, and they are tuned against Euan's
Take and Reject answers alone (`agent_desk/flags/tune.py`). No trade outcome is read.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta, timezone

from agent_desk.features import pin_bar, swing_points, true_ranges
from agent_desk.flags.candidates import BEAR, BULL, atr_series
from agent_desk.schemas import Candle

SWING_SIDE_BARS = 2  # a pivot needs this many bars either side, so it is blind for 2 bars
PIN_WICK_RATIO = 0.5  # a trigger bar whose wick is at least half its range, the right way round

REQUIREMENTS = ("break", "retest", "pin")


@dataclass(frozen=True)
class LevelParams:
    """What makes a swing a level worth breaking.

    The first study showed the plain version is far too generous: any pivot with two bars
    either side counts, so a pole breaks "a level" nine times out of ten. Euan ticks the box
    on a third of them, and his are a near subset of the detector's, so these knobs exist to
    find which pivots he means.
    """

    side_bars: int = 2  # bars either side of the pivot, so a bigger number is a rarer pivot
    min_prominence_atr: float = 0.0  # how far the pivot stands clear of its neighbourhood
    min_age_bars: int = 0  # bars between the pivot and the start of the pole
    min_touches: int = 1  # how often price had come back to it before the pole
    touch_atr: float = 0.25  # how near counts as coming back to it

    def label(self) -> str:
        return (f"side={self.side_bars} prom>={self.min_prominence_atr} age>={self.min_age_bars} "
                f"touches>={self.min_touches}")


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
    level: LevelParams = field(default_factory=LevelParams)  # what counts as a level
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


PROMINENCE_WINDOW = 10  # bars either side a pivot is compared against, for how far it stands clear


def _prominence(candles: list[Candle], index: int, kind: str) -> float:
    """How far the pivot stands clear of the bars around it, in price."""
    lo = max(0, index - PROMINENCE_WINDOW)
    hi = min(len(candles), index + PROMINENCE_WINDOW + 1)
    neighbours = [c for j, c in enumerate(candles[lo:hi], start=lo) if j != index]
    if not neighbours:
        return 0.0
    if kind == "high":
        return candles[index].high - max(c.high for c in neighbours)
    return min(c.low for c in neighbours) - candles[index].low


def _touches(candles: list[Candle], upto: int, price: float, near: float, kind: str, skip: int) -> int:
    """How many bars before the pole came back to the level, counting a run of them once."""
    count, running = 0, False
    for j, c in enumerate(candles[:upto]):
        if j == skip:
            continue
        hit = abs(c.high - price) <= near if kind == "high" else abs(c.low - price) <= near
        if hit and not running:
            count += 1
        running = hit
    return count


def _levels_before(candles: list[Candle], pole_start: int, kind: str,
                   lp: LevelParams = LevelParams(), atr_value: float = 0.0) -> list[float]:
    """Swing levels the market had already drawn before the pole began, filtered by `lp`."""
    visible = candles[: pole_start + 1]
    if len(visible) < 2 * lp.side_bars + 1:
        return []
    out = []
    for s in swing_points(visible, lp.side_bars, lp.side_bars):
        if s.kind != kind:
            continue
        if pole_start - s.index < lp.min_age_bars:
            continue
        if lp.min_prominence_atr and atr_value:
            if _prominence(visible, s.index, kind) < lp.min_prominence_atr * atr_value:
                continue
        if lp.min_touches > 1:
            near = lp.touch_atr * atr_value if atr_value else 0.0
            if _touches(visible, pole_start + 1, s.price, near, kind, s.index) < lp.min_touches:
                continue
        out.append(s.price)
    return out


def _level_broken(candles: list[Candle], pole_start: int, pole_end: int, direction: str,
                  atr_value: float, break_atr: float, lp: LevelParams = LevelParams()) -> float | None:
    """The level the pole closed through, if it closed through one: the nearest it cleared."""
    close = candles[pole_end].close
    start = candles[pole_start].open
    margin = break_atr * atr_value
    kind = "high" if direction == BULL else "low"
    levels = _levels_before(candles, pole_start, kind, lp, atr_value)
    if direction == BULL:
        cleared = [p for p in levels if start <= p <= close - margin]
        return max(cleared) if cleared else None
    cleared = [p for p in levels if close + margin <= p <= start]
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

            level = _level_broken(candles, pole_start, pole_end, direction, atr_value,
                                  params.break_atr, params.level)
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
