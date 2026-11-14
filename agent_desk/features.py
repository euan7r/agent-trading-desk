"""Deterministic technical features.

Pure functions over candles: no network, no LLM, no clock unless one is passed
in. The Technical agent reasons over these numbers; it never has to count
swings or compute an ATR itself, which is where LLMs make arithmetic mistakes.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, time
from typing import Any
from zoneinfo import ZoneInfo

from agent_desk.fx import pip_size
from agent_desk.schemas import Candle

# Local trading hours for each centre. Using local clocks keeps DST correct.
SESSIONS: dict[str, tuple[str, time, time]] = {
    "tokyo": ("Asia/Tokyo", time(9, 0), time(18, 0)),
    "london": ("Europe/London", time(8, 0), time(16, 30)),
    "new_york": ("America/New_York", time(8, 0), time(17, 0)),
}


# ---------------------------------------------------------------- indicators


def true_ranges(candles: list[Candle]) -> list[float]:
    out = []
    for i, c in enumerate(candles):
        if i == 0:
            out.append(c.high - c.low)
        else:
            prev = candles[i - 1].close
            out.append(max(c.high - c.low, abs(c.high - prev), abs(c.low - prev)))
    return out


def atr(candles: list[Candle], period: int = 14) -> float | None:
    """Wilder's average true range. None if there are not enough candles."""
    if period <= 0:
        raise ValueError("period must be positive")
    if len(candles) < period + 1:
        return None
    trs = true_ranges(candles)[1:]  # the first candle has no previous close
    value = sum(trs[:period]) / period
    for tr in trs[period:]:
        value = (value * (period - 1) + tr) / period
    return value


def ema(values: list[float], period: int) -> float | None:
    """Exponential moving average seeded with the simple average of the first `period` values."""
    if period <= 0:
        raise ValueError("period must be positive")
    if len(values) < period:
        return None
    k = 2 / (period + 1)
    value = sum(values[:period]) / period
    for v in values[period:]:
        value = v * k + value * (1 - k)
    return value


# ---------------------------------------------------------------- swing structure


@dataclass(frozen=True)
class Swing:
    index: int
    time: datetime
    price: float
    kind: str        # "high" or "low"
    label: str = ""  # HH, LH, HL, LL; empty for the first swing of its kind


def swing_points(candles: list[Candle], left: int = 2, right: int = 2) -> list[Swing]:
    """Fractal pivots: a high above the `left` highs before it and the `right` highs after it.

    The last `right` candles can never be confirmed pivots, by construction.
    """
    swings: list[Swing] = []
    for i in range(left, len(candles) - right):
        c = candles[i]
        before, after = candles[i - left : i], candles[i + 1 : i + 1 + right]
        if all(c.high > x.high for x in before) and all(c.high >= x.high for x in after):
            swings.append(Swing(i, c.time, c.high, "high"))
        if all(c.low < x.low for x in before) and all(c.low <= x.low for x in after):
            swings.append(Swing(i, c.time, c.low, "low"))
    return swings


def label_swings(swings: list[Swing]) -> list[Swing]:
    """Tag each swing against the previous swing of the same kind: HH/LH for highs, HL/LL for lows."""
    last: dict[str, float] = {}
    out = []
    for s in swings:
        label = ""
        if s.kind in last:
            higher = s.price > last[s.kind]
            label = ("HH" if higher else "LH") if s.kind == "high" else ("HL" if higher else "LL")
        last[s.kind] = s.price
        out.append(Swing(s.index, s.time, s.price, s.kind, label))
    return out


def trend_from_swings(labelled: list[Swing]) -> str:
    """'up' on HH + HL, 'down' on LH + LL, otherwise 'range'."""
    last_high = next((s.label for s in reversed(labelled) if s.kind == "high" and s.label), "")
    last_low = next((s.label for s in reversed(labelled) if s.kind == "low" and s.label), "")
    if last_high == "HH" and last_low == "HL":
        return "up"
    if last_high == "LH" and last_low == "LL":
        return "down"
    return "range"


# ---------------------------------------------------------------- levels and sessions


def key_levels(candles: list[Candle], swings: list[Swing], lookback: int = 20, n_swings: int = 3) -> dict[str, Any]:
    recent = candles[-lookback:]
    return {
        "range_high": max(c.high for c in recent),
        "range_low": min(c.low for c in recent),
        "swing_highs": [s.price for s in swings if s.kind == "high"][-n_swings:],
        "swing_lows": [s.price for s in swings if s.kind == "low"][-n_swings:],
    }


def active_sessions(now: datetime) -> list[str]:
    """Which trading centres are open at `now` (timezone aware). Weekends are closed."""
    if now.tzinfo is None:
        raise ValueError("now must be timezone aware")
    out = []
    for name, (tz, start, end) in SESSIONS.items():
        local = now.astimezone(ZoneInfo(tz))
        if local.weekday() < 5 and start <= local.time() < end:
            out.append(name)
    return out


# ---------------------------------------------------------------- bundles for agents


def _round(price: float | None, instrument: str) -> float | None:
    if price is None:
        return None
    return round(price, 3 if pip_size(instrument) == 0.01 else 5)


def timeframe_features(
    instrument: str, candles: list[Candle], atr_period: int = 14, tail: int = 8
) -> dict[str, Any]:
    """Structure, levels and indicators for one timeframe. Uses completed candles only."""
    candles = [c for c in candles if c.complete]
    if len(candles) < 10:
        return {"error": f"only {len(candles)} completed candles"}

    def r(x: float | None) -> float | None:
        return _round(x, instrument)

    closes = [c.close for c in candles]
    swings = label_swings(swing_points(candles))
    last = closes[-1]
    emas = {p: ema(closes, p) for p in (20, 50, 200)}
    levels = key_levels(candles, swings)
    a = atr(candles, atr_period)
    return {
        "last_close": r(last),
        "trend": trend_from_swings(swings),
        "recent_swings": [
            {"t": s.time.strftime("%Y-%m-%d %H:%M"), "kind": s.kind, "price": r(s.price), "label": s.label}
            for s in swings[-6:]
        ],
        "atr": r(a),
        "atr_pips": round(a / pip_size(instrument), 1) if a else None,
        "ema": {f"ema{p}": r(v) for p, v in emas.items()},
        "price_vs_ema": {
            f"ema{p}": ("above" if last > v else "below") for p, v in emas.items() if v is not None
        },
        "levels": {
            k: ([r(x) for x in v] if isinstance(v, list) else r(v)) for k, v in levels.items()
        },
        "change_pct": {
            f"{n}_bars": round((last / closes[-1 - n] - 1) * 100, 2) for n in (5, 20) if len(closes) > n
        },
        "last_candles": [
            {"t": c.time.strftime("%m-%d %H:%M"), "o": r(c.open), "h": r(c.high), "l": r(c.low), "c": r(c.close)}
            for c in candles[-tail:]
        ],
    }


def build_features(
    instrument: str,
    daily: list[Candle],
    h4: list[Candle],
    now: datetime,
    atr_period: int = 14,
) -> dict[str, Any]:
    """Everything the Technical agent sees for one pair."""
    d = timeframe_features(instrument, daily, atr_period)
    completed_daily = [c for c in daily if c.complete]
    if len(completed_daily) >= 1 and "error" not in d:
        prev = completed_daily[-1]
        d["previous_day"] = {"high": _round(prev.high, instrument), "low": _round(prev.low, instrument)}
    return {
        "instrument": instrument,
        "pip_size": pip_size(instrument),
        "sessions_open": active_sessions(now),
        "D": d,
        "H4": timeframe_features(instrument, h4, atr_period),
    }


def price_summary(features: dict[str, Any]) -> dict[str, Any]:
    """The slimmer price context the Macro agent gets: trend and momentum, no entry detail."""
    out: dict[str, Any] = {}
    for tf in ("D", "H4"):
        f = features.get(tf, {})
        if "error" in f:
            out[tf] = f
            continue
        out[tf] = {k: f.get(k) for k in ("last_close", "trend", "atr_pips", "price_vs_ema", "change_pct")}
        out[tf]["range_high"] = f["levels"]["range_high"]
        out[tf]["range_low"] = f["levels"]["range_low"]
    return out
