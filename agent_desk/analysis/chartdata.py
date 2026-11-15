"""Everything one price chart needs, as a JSON ready dict.

Candles, the overlays the agents see (EMA 20/50/200, previous day high and low, swing levels,
pin bars), the entry, stop and target of each open trade, and entry and exit markers coloured by
setup.

Times are shown in UK time. Lightweight Charts draws whatever timestamp it is given as if it were UTC,
so every intraday time is shifted by the Europe/London offset in force at that moment. A daily candle
opens at 17:00 New York (22:00 UK) the evening before; like TradingView, it is labelled with the
trading day it belongs to, not the evening it opened.
"""

from __future__ import annotations

from bisect import bisect_right
from datetime import datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

from agent_desk import features as feat
from agent_desk.fx import pip_size
from agent_desk.schemas import Candle

TIMEFRAMES = ("M15", "H1", "H4", "D")
PRICES = {"B": "bid", "M": "mid", "A": "ask"}
UK = ZoneInfo("Europe/London")
NEW_YORK = ZoneInfo("America/New_York")
EMA_PERIODS = (20, 50, 200)
SETUP_COLORS = {
    "pin_bar_rejection": "#e6a700",
    "fakeout": "#a855f7",
    "trend_continuation": "#2563eb",
    "macro_only": "#0d9488",
    "none": "#6b7280",
}


def ts(when: datetime | str) -> int:
    if isinstance(when, str):
        when = datetime.fromisoformat(when)
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    return int(when.timestamp())


def trading_day(candle_open: datetime):
    """The trading day a daily candle belongs to: it opens at 17:00 New York the evening before."""
    return (candle_open.astimezone(NEW_YORK) + timedelta(hours=7)).date()


def chart_time(when: datetime, timeframe: str) -> int:
    """The timestamp to hand the chart so its axis reads in UK time (or, for daily candles, the trading day)."""
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    if timeframe == "D":
        day = trading_day(when)
        return int(datetime(day.year, day.month, day.day, tzinfo=timezone.utc).timestamp())
    return int(when.timestamp() + when.astimezone(UK).utcoffset().total_seconds())


def setup_color(setup: str | None) -> str:
    return SETUP_COLORS.get(setup or "none", SETUP_COLORS["none"])


def _snap(times: list[int], shown: list[int], when: int) -> int | None:
    """The chart time of the candle that contains `when`; None if it is before the first candle."""
    i = bisect_right(times, when)
    return shown[i - 1] if i else None


def chart_payload(
    instrument: str,
    timeframe: str,
    candles: list[Candle],
    daily: list[Candle],
    open_trades: list[dict[str, Any]],
    closed_trades: list[dict[str, Any]],
    price: str = "B",
    now: datetime | None = None,
) -> dict[str, Any]:
    digits = 3 if pip_size(instrument) == 0.01 else 5
    r = lambda x: round(x, digits)  # noqa: E731
    ordered, candles, seen = sorted(candles, key=lambda c: c.time), [], None
    for c in ordered:  # the chart needs strictly increasing times, also across a clock change
        shown_at = chart_time(c.time, timeframe)
        if seen is None or shown_at > seen:
            candles.append(c)
            seen = shown_at
    done = [c for c in candles if c.complete]
    times = [ts(c.time) for c in candles]
    shown = [chart_time(c.time, timeframe) for c in candles]
    at_candle = lambda c: chart_time(c.time, timeframe)  # noqa: E731

    closes = [c.close for c in done]
    emas = {}
    for period in EMA_PERIODS:
        values = feat.ema_series(closes, period)
        emas[str(period)] = [{"time": at_candle(c), "value": r(v)} for c, v in zip(done[period - 1:], values)]

    daily_done = [c for c in daily if c.complete]
    prev_day = {"high": r(daily_done[-1].high), "low": r(daily_done[-1].low)} if daily_done else None

    swings = feat.label_swings(feat.swing_points(done)) if len(done) >= 5 else []
    levels = {
        "highs": [{"price": r(s.price), "label": s.label or "H"} for s in swings if s.kind == "high"][-3:],
        "lows": [{"price": r(s.price), "label": s.label or "L"} for s in swings if s.kind == "low"][-3:],
    }

    pins = [{"time": at_candle(c), "direction": kind} for c in done if (kind := feat.pin_bar(c))]

    trades, markers = [], []
    for t in open_trades:
        if t["instrument"] != instrument:
            continue
        color = setup_color(t.get("setup"))
        trades.append({
            "side": t["side"], "units": t["units"], "setup": t.get("setup") or "none", "color": color,
            "entry": r(t["entry"]), "stop": r(t["stop"]) if t.get("stop") else None,
            "target": r(t["target"]) if t.get("target") else None, "source": t.get("source"),
            "oanda_trade_id": t.get("oanda_trade_id"),
        })
        at = _snap(times, shown, ts(t["opened_at"])) if t.get("opened_at") else None
        if at is not None:
            markers.append(_entry_marker(at, t["side"], t.get("setup"), color))
    for t in closed_trades:
        if t["instrument"] != instrument:
            continue
        color = setup_color(t.get("setup"))
        at = _snap(times, shown, ts(t["opened_at"]))
        if at is not None:
            markers.append(_entry_marker(at, t["side"], t.get("setup"), color))
        out = _snap(times, shown, ts(t["closed_at"]))
        if out is not None:
            r_mult = t.get("r_multiple")
            label = f"exit {r_mult:+.1f}R" if r_mult is not None else "exit"
            markers.append({"time": out, "position": "aboveBar" if t["side"] == "long" else "belowBar",
                            "shape": "circle", "color": color, "text": label})
    markers.sort(key=lambda m: m["time"])

    return {
        "instrument": instrument,
        "timeframe": timeframe,
        "digits": digits,
        "price": price,
        "price_name": PRICES.get(price, price),
        "timezone": "Europe/London",
        "updated": (now or datetime.now(timezone.utc)).astimezone(UK).strftime("%H:%M:%S UK"),
        "candles": [{"time": t, "open": r(c.open), "high": r(c.high), "low": r(c.low), "close": r(c.close)}
                    for t, c in zip(shown, candles)],
        "ema": emas,
        "prev_day": prev_day,
        "swings": levels,
        "pins": pins,
        "trades": trades,
        "markers": markers,
        "setup_colors": SETUP_COLORS,
    }


def _entry_marker(at: int, side: str, setup: str | None, color: str) -> dict[str, Any]:
    long = side == "long"
    return {"time": at, "position": "belowBar" if long else "aboveBar", "shape": "arrowUp" if long else "arrowDown",
            "color": color, "text": f"{side} {setup or 'none'}"}
