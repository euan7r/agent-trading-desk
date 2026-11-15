"""Checks that the candles the chart draws are right: printable rows to compare against TradingView,
and an internal consistency check between timeframes.

Consistency: a 4 hour candle is built from the same ticks as the 1 hour candles inside it, so its open
must be the first hour's open, its high the highest high, its low the lowest low and its close the last
hour's close. The same holds for a daily candle and its 4 hour candles. Any difference means the
timeframes are not aligned the way we think they are.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from agent_desk.analysis.chartdata import UK, trading_day
from agent_desk.fx import pip_size
from agent_desk.schemas import Candle

STEP = {"M15": timedelta(minutes=15), "H1": timedelta(hours=1), "H4": timedelta(hours=4), "D": timedelta(hours=24)}
FIELDS = ("open", "high", "low", "close")


@dataclass(frozen=True)
class Mismatch:
    instrument: str
    timeframe: str      # the larger candle
    inside: str         # the smaller candles it was rebuilt from
    opened_uk: str
    field: str
    candle: float | None
    rebuilt: float | None
    pieces: int

    def __str__(self) -> str:
        if self.pieces == 0:
            return f"{self.instrument} {self.timeframe} {self.opened_uk}: no {self.inside} candles inside it"
        return (f"{self.instrument} {self.timeframe} {self.opened_uk}: {self.field} is {self.candle} but the "
                f"{self.pieces} {self.inside} candles inside give {self.rebuilt}")


def uk_time(candle: Candle) -> str:
    return candle.time.astimezone(UK).strftime("%a %d %b %Y %H:%M")


def rows(instrument: str, timeframe: str, candles: list[Candle], last: int = 5) -> list[dict[str, Any]]:
    """The last few candles, oldest first, with UK open times, ready to print."""
    digits = 3 if pip_size(instrument) == 0.01 else 5
    out = []
    for c in sorted(candles, key=lambda c: c.time)[-last:]:
        out.append({
            "opened_uk": uk_time(c),
            "trading_day": trading_day(c.time).strftime("%a %d %b") if timeframe == "D" else "",
            "open": f"{c.open:.{digits}f}", "high": f"{c.high:.{digits}f}",
            "low": f"{c.low:.{digits}f}", "close": f"{c.close:.{digits}f}",
            "complete": c.complete,
        })
    return out


def check_aggregation(
    instrument: str, timeframe: str, candles: list[Candle], inside: str, pieces: list[Candle], tolerance: float = 1e-9
) -> tuple[int, list[Mismatch]]:
    """Rebuild each completed `timeframe` candle from the `inside` candles within it and compare.

    Returns (candles checked, mismatches). A candle is only checked when the smaller candles reach
    back far enough to cover it, and it is skipped while any of its pieces is still forming.
    """
    candles = sorted(candles, key=lambda c: c.time)
    pieces = sorted(pieces, key=lambda c: c.time)
    if not pieces:
        return 0, []
    checked, problems = 0, []
    for i, big in enumerate(candles):
        if not big.complete or big.time < pieces[0].time:
            continue
        end = big.time + STEP[timeframe]
        if i + 1 < len(candles):  # the next candle's open is the true end (a day is 23 or 25 hours when clocks change)
            end = min(candles[i + 1].time, end + timedelta(hours=1))
        within = [p for p in pieces if big.time <= p.time < end]
        if any(not p.complete for p in within):
            continue
        checked += 1
        if not within:
            problems.append(Mismatch(instrument, timeframe, inside, uk_time(big), "", None, None, 0))
            continue
        rebuilt = {"open": within[0].open, "high": max(p.high for p in within),
                   "low": min(p.low for p in within), "close": within[-1].close}
        for name in FIELDS:
            if abs(getattr(big, name) - rebuilt[name]) > tolerance:
                problems.append(Mismatch(instrument, timeframe, inside, uk_time(big), name,
                                         getattr(big, name), rebuilt[name], len(within)))
    return checked, problems
