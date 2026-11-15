"""Performance maths: equity series, benchmarks, risk statistics and trade breakdowns.

Pure functions over plain lists, so every number on the Performance page can be
tested without a database, a network or Streamlit. A series is a list of
(date, value) pairs in date order.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from datetime import date, datetime
from typing import Any

from agent_desk import features as feat
from agent_desk.attribution import SetupStats, _stats
from agent_desk.schemas import Candle

Series = list[tuple[date, float]]
TRADING_DAYS = 252


# ---------------------------------------------------------------- series helpers


def daily_equity(rows: list[dict[str, Any]]) -> Series:
    """The last equity snapshot of each UTC day, from rows of the `equity` table."""
    by_day: dict[date, float] = {}
    for row in sorted(rows, key=lambda r: r["ts"]):
        by_day[datetime.fromisoformat(row["ts"]).date()] = float(row["equity"])
    return sorted(by_day.items())


def daily_closes(candles: list[Candle]) -> Series:
    return [(c.time.date(), c.close) for c in candles if c.complete]


def returns(series: Series) -> list[float]:
    return [b[1] / a[1] - 1 for a, b in zip(series, series[1:]) if a[1]]


def clip(series: Series, start: date | None = None, end: date | None = None) -> Series:
    return [(d, v) for d, v in series if (start is None or d >= start) and (end is None or d <= end)]


def rebase(series: Series, start_value: float) -> Series:
    """Scale a series so it starts at `start_value`: how that money would have done in this asset."""
    if not series or not series[0][1]:
        return []
    k = start_value / series[0][1]
    return [(d, v * k) for d, v in series]


def _std(xs: list[float]) -> float | None:
    if len(xs) < 2:
        return None
    mean = sum(xs) / len(xs)
    return math.sqrt(sum((x - mean) ** 2 for x in xs) / (len(xs) - 1))


def volatility(series: Series) -> float | None:
    """Annualised standard deviation of daily returns."""
    sd = _std(returns(series))
    return None if sd is None else sd * math.sqrt(TRADING_DAYS)


def sharpe(series: Series, cash: Series | None = None) -> float | None:
    """Annualised Sharpe ratio of daily returns, over cash when a cash series for the same days is given."""
    rets = returns(series)
    if cash:
        cash_by_day = dict(cash)
        paired = [(a, b) for a, b in zip(series, series[1:]) if a[0] in cash_by_day and b[0] in cash_by_day and a[1]]
        rets = [b[1] / a[1] - 1 - (cash_by_day[b[0]] / cash_by_day[a[0]] - 1) for a, b in paired]
    sd = _std(rets)
    if not sd:
        return None
    return sum(rets) / len(rets) / sd * math.sqrt(TRADING_DAYS)


def max_drawdown(series: Series) -> float | None:
    """The worst peak to trough fall as a negative fraction (-0.08 = down 8%). 0.0 if it never fell."""
    if len(series) < 2:
        return None
    peak, worst = series[0][1], 0.0
    for _, v in series:
        peak = max(peak, v)
        if peak:
            worst = min(worst, v / peak - 1)
    return worst


def total_return(series: Series) -> float | None:
    return series[-1][1] / series[0][1] - 1 if len(series) >= 2 and series[0][1] else None


def correlation(a: Series, b: Series) -> float | None:
    """Correlation of daily returns on the days both series have."""
    common = sorted(set(d for d, _ in a) & set(d for d, _ in b))
    da, db = dict(a), dict(b)
    ra, rb = returns([(d, da[d]) for d in common]), returns([(d, db[d]) for d in common])
    if len(ra) < 3:
        return None
    sa, sb = _std(ra), _std(rb)
    if not sa or not sb:
        return None
    ma, mb = sum(ra) / len(ra), sum(rb) / len(rb)
    cov = sum((x - ma) * (y - mb) for x, y in zip(ra, rb)) / (len(ra) - 1)
    return cov / (sa * sb)


# ---------------------------------------------------------------- benchmarks


def cash_at_rate(rates: Series, days: list[date], start_value: float) -> Series:
    """Cash earning an overnight rate (annual %, e.g. SONIA), compounded daily on an actual/365 basis.

    Each calendar day earns the most recent rate published on or before it.
    """
    if not days:
        return []
    rates = sorted(rates)
    out, value, i, rate = [(days[0], start_value)], start_value, 0, None
    for prev, day in zip(days, days[1:]):
        while i < len(rates) and rates[i][0] <= prev:
            rate = rates[i][1]
            i += 1
        value *= (1 + (rate or 0.0) / 100 / 365) ** (day - prev).days
        out.append((day, value))
    return out


def vol_matched(benchmark: Series, target_vol: float | None) -> Series:
    """The benchmark with its daily returns scaled so its volatility equals `target_vol`.

    Answers "what if I had held the index at the same risk the desk ran?". Empty if either volatility is unknown.
    """
    own = volatility(benchmark)
    if not benchmark or not own or target_vol is None:
        return []
    k = target_vol / own
    out, value = [benchmark[0]], benchmark[0][1]
    for r, (day, _) in zip(returns(benchmark), benchmark[1:]):
        value *= 1 + r * k
        out.append((day, value))
    return out


def trend_baseline(
    candles: dict[str, list[Candle]],
    to_account: Callable[[str, date], float],
    start_equity: float,
    risk_pct: float,
    start: date,
    atr_period: int = 14,
    stop_atr: float = 1.5,
    fast: int = 20,
    slow: int = 50,
) -> Series:
    """A deliberately simple trend follower on the same pairs with the same risk per trade.

    Each pair is always long when its daily EMA `fast` is above EMA `slow` and short when below. When the
    signal flips, the position is resized so that a move of `stop_atr` x daily ATR against it would lose
    `risk_pct` % of equity: the same sizing rule the desk uses. Marked to market on daily closes; the
    only exit is the next flip. `to_account(pair, day)` converts the pair's quote currency into account currency.
    """
    series = {p: [c for c in cs if c.complete] for p, cs in candles.items()}
    days = sorted({c.time.date() for cs in series.values() for c in cs if c.time.date() >= start})
    index = {p: {c.time.date(): i for i, c in enumerate(cs)} for p, cs in series.items()}
    ema_f = {p: feat.ema_series([c.close for c in cs], fast) for p, cs in series.items()}
    ema_s = {p: feat.ema_series([c.close for c in cs], slow) for p, cs in series.items()}

    equity = start_equity
    units: dict[str, float] = {p: 0.0 for p in series}
    out: Series = []
    for day in days:
        for pair, cs in series.items():
            i = index[pair].get(day)
            if i is None or i == 0:
                continue
            conv = to_account(pair, day)
            equity += units[pair] * (cs[i].close - cs[i - 1].close) * conv
        for pair, cs in series.items():  # then set tomorrow's positions from today's close
            i = index[pair].get(day)
            if i is None or i < slow - 1:
                continue
            signal = 1 if ema_f[pair][i - (fast - 1)] > ema_s[pair][i - (slow - 1)] else -1
            if units[pair] * signal > 0:
                continue  # already positioned this way
            atr = feat.atr(cs[max(0, i - 5 * atr_period): i + 1], atr_period)
            conv = to_account(pair, day)
            units[pair] = signal * (equity * risk_pct / 100) / (stop_atr * atr * conv) if atr and conv else 0.0
        out.append((day, equity))
    return out


# ---------------------------------------------------------------- one table of headline numbers


def summary_row(name: str, series: Series, cash: Series | None = None, market: Series | None = None) -> dict[str, Any]:
    return {
        "name": name,
        "days": len(series),
        "total_return": total_return(series),
        "volatility": volatility(series),
        "sharpe": sharpe(series, cash),
        "max_drawdown": max_drawdown(series),
        "corr_to_market": correlation(series, market) if market else None,
    }


# ---------------------------------------------------------------- trade breakdowns


def group_stats(trades: list[dict[str, Any]], key: str) -> list[SetupStats]:
    """Trades, win rate, average R, expectancy, P&L and holding time per value of `key` (setup, gate_path, instrument)."""
    groups: dict[str, list[dict[str, Any]]] = {}
    for t in trades:
        groups.setdefault(str(t.get(key) or "unknown"), []).append(t)
    return [_stats(name, rows) for name, rows in sorted(groups.items())]


def r_distribution(trades: list[dict[str, Any]], width: float = 0.5) -> list[tuple[str, int]]:
    """Histogram of R multiples: (label, count) per bucket of `width` R, lowest first, empty buckets included."""
    rs = [t["r_multiple"] for t in trades if t.get("r_multiple") is not None]
    if not rs:
        return []
    lo, hi = math.floor(min(rs) / width), math.floor(max(rs) / width)
    counts = {b: 0 for b in range(lo, hi + 1)}
    for r in rs:
        counts[math.floor(r / width)] += 1
    return [(f"{b * width:+.1f} to {(b + 1) * width:+.1f}R", n) for b, n in counts.items()]
