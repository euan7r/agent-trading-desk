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

from agent_desk.config import FeatureSettings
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


def ema_series(values: list[float], period: int) -> list[float]:
    """EMA at every bar from index `period - 1` on, seeded with the simple average of the first `period` values."""
    if period <= 0:
        raise ValueError("period must be positive")
    if len(values) < period:
        return []
    k = 2 / (period + 1)
    out = [sum(values[:period]) / period]
    for v in values[period:]:
        out.append(v * k + out[-1] * (1 - k))
    return out


def ema(values: list[float], period: int) -> float | None:
    """The latest EMA value. None if there are not enough values."""
    series = ema_series(values, period)
    return series[-1] if series else None


def ema_state(
    closes: list[float], atr_value: float | None, fast: int = 20, slow: int = 50,
    slope_bars: int = 5, flat_atr: float = 0.25, tangled_atr: float = 0.5,
) -> dict[str, Any] | None:
    """Are the fast and slow EMAs flat or tangled? Measured in ATRs so it compares across pairs.

    - slope: how far each EMA moved over the last `slope_bars` bars. Flat = less than `flat_atr` ATR.
    - gap: fast minus slow. Tangled = gap under `tangled_atr` ATR, or the two crossed within `slope_bars` bars.
    None if there is no ATR or not enough history.
    """
    f, s = ema_series(closes, fast), ema_series(closes, slow)
    if not atr_value or len(s) <= slope_bars:
        return None
    f = f[-len(s):]  # align: both now end at the last close
    gaps = [a - b for a, b in zip(f, s)]
    bars_since_cross = next(
        (n for n in range(1, len(gaps)) if (gaps[-n] > 0) != (gaps[-n - 1] > 0)), None
    )
    f_slope, s_slope = (f[-1] - f[-1 - slope_bars]) / atr_value, (s[-1] - s[-1 - slope_bars]) / atr_value
    gap = gaps[-1] / atr_value
    crossed_recently = bars_since_cross is not None and bars_since_cross <= slope_bars
    return {
        f"ema{fast}_slope_atr": round(f_slope, 2),
        f"ema{slow}_slope_atr": round(s_slope, 2),
        f"ema{fast}_flat": abs(f_slope) < flat_atr,
        f"ema{slow}_flat": abs(s_slope) < flat_atr,
        "gap_atr": round(gap, 2),
        "bars_since_cross": bars_since_cross,
        "tangled": abs(gap) < tangled_atr or crossed_recently,
    }


def distance_in_atr(price: float, reference: float | None, atr_value: float | None) -> float | None:
    """Signed distance of price from a reference (e.g. the 20 EMA) in ATRs. Positive = price above."""
    if reference is None or not atr_value:
        return None
    return (price - reference) / atr_value


# ---------------------------------------------------------------- candle shape and chop

PIN_BAR_WICK_RATIO = 2 / 3


def candle_anatomy(c: Candle) -> dict[str, float]:
    """Wicks and body as fractions of the candle's range. All zero for a candle with no range."""
    rng = c.high - c.low
    if rng <= 0:
        return {"range": 0.0, "upper_wick": 0.0, "lower_wick": 0.0, "body": 0.0}
    top, bottom = max(c.open, c.close), min(c.open, c.close)
    return {"range": rng, "upper_wick": (c.high - top) / rng, "lower_wick": (bottom - c.low) / rng,
            "body": (top - bottom) / rng}


def pin_bar(c: Candle, min_wick_ratio: float = PIN_BAR_WICK_RATIO) -> str | None:
    """'bullish' if the lower wick is at least `min_wick_ratio` of the range (lower prices were
    rejected), 'bearish' for the upper wick, otherwise None."""
    a = candle_anatomy(c)
    if a["range"] <= 0:
        return None
    if a["lower_wick"] >= min_wick_ratio - 1e-9:
        return "bullish"
    if a["upper_wick"] >= min_wick_ratio - 1e-9:
        return "bearish"
    return None


def is_inside_bar(c: Candle, prev: Candle) -> bool:
    """The whole candle sits within the previous candle's range."""
    return c.high <= prev.high and c.low >= prev.low


def inside_bar_run(candles: list[Candle]) -> int:
    """How many of the most recent candles in a row are inside bars."""
    n = 0
    for i in range(len(candles) - 1, 0, -1):
        if not is_inside_bar(candles[i], candles[i - 1]):
            break
        n += 1
    return n


def overlap_ratio(candles: list[Candle], bars: int = 5) -> float | None:
    """Average share of each of the last `bars` candles' range that overlaps the candle before it.

    Near 1 = candles stacked on top of each other (chop). Near 0 = each candle clears the last (trend).
    """
    if bars <= 0:
        raise ValueError("bars must be positive")
    if len(candles) < bars + 1:
        return None
    shares = []
    for prev, c in zip(candles[-bars - 1 : -1], candles[-bars:]):
        rng = c.high - c.low
        overlap = max(min(c.high, prev.high) - max(c.low, prev.low), 0.0)
        shares.append(overlap / rng if rng > 0 else (1.0 if prev.low <= c.close <= prev.high else 0.0))
    return sum(shares) / bars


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
    instrument: str, candles: list[Candle], atr_period: int = 14, tail: int = 8,
    params: FeatureSettings | None = None,
) -> dict[str, Any]:
    """Structure, levels and indicators for one timeframe. Uses completed candles only."""
    p = params or FeatureSettings()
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
    dist = distance_in_atr(last, emas[20], a)
    overlap = overlap_ratio(candles, p.overlap_bars)
    shape = candle_anatomy(candles[-1])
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
        "dist_from_ema20_atr": round(dist, 2) if dist is not None else None,  # signed: + above, - below
        "ema_state": ema_state(closes, a, 20, 50, p.ema_slope_bars, p.ema_flat_atr, p.ema_tangled_atr),
        "range_state": {
            "inside_bar": is_inside_bar(candles[-1], candles[-2]),  # last completed candle vs the one before
            "inside_bars_in_a_row": inside_bar_run(candles),
            "overlap_ratio": round(overlap, 2) if overlap is not None else None,
        },
        "last_candle_shape": {  # wicks and body as a share of the candle's range
            "upper_wick": round(shape["upper_wick"], 2), "lower_wick": round(shape["lower_wick"], 2),
            "body": round(shape["body"], 2), "range_atr": round(shape["range"] / a, 2) if a else None,
        },
        "recent_pin_bars": [
            {"t": c.time.strftime("%Y-%m-%d %H:%M"), "direction": kind,
             "wick_ratio": round(max(candle_anatomy(c)["upper_wick"], candle_anatomy(c)["lower_wick"]), 2),
             "wick_extreme": r(c.low if kind == "bullish" else c.high), "close": r(c.close)}
            for c in candles[-p.pin_bar_lookback:] if (kind := pin_bar(c, p.pin_bar_wick_ratio))
        ],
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
    price: float | None = None,
    params: FeatureSettings | None = None,
) -> dict[str, Any]:
    """Everything the Technical agent sees for one pair. `price` is the live mid, when there is one."""
    d = timeframe_features(instrument, daily, atr_period, params=params)
    completed_daily = [c for c in daily if c.complete]
    if len(completed_daily) >= 1 and "error" not in d:
        prev = completed_daily[-1]
        d["previous_day"] = {"high": _round(prev.high, instrument), "low": _round(prev.low, instrument)}
        if price is not None:
            d["range_state"]["price_inside_previous_day"] = prev.low <= price <= prev.high
    uk = now.astimezone(ZoneInfo("Europe/London"))
    return {
        "instrument": instrument,
        "pip_size": pip_size(instrument),
        "sessions_open": active_sessions(now),
        "clock_uk": {"day": uk.strftime("%A"), "time": uk.strftime("%H:%M")},
        "D": d,
        "H4": timeframe_features(instrument, h4, atr_period, params=params),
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
