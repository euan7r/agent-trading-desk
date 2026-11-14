"""Performance per playbook setup, read back from the event log.

Pure functions over rows of the `closed_trades` and `technical_views` tables,
so the numbers can be tested without a database. `scripts/setup_report.py`
prints the result.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from agent_desk.schemas import Bias, Setup

TRADED = "traded"


@dataclass(frozen=True)
class SetupStats:
    setup: str
    trades: int
    win_rate: float | None        # share of trades with pnl > 0
    avg_r: float | None           # mean R multiple, over trades that had a stop
    expectancy: float | None      # account currency per trade: win rate x avg win - loss rate x avg loss
    total_pnl: float
    avg_hold_hours: float | None


@dataclass(frozen=True)
class ViewStats:
    setup: str
    seen: int                     # views naming this setup
    directional: int              # of those, long or short (the rest were neutral: blocked by a playbook rule)
    traded: int
    filtered_at: dict[str, int] = field(default_factory=dict)  # stage → count, for views that did not trade


def _mean(xs: list[float]) -> float | None:
    return sum(xs) / len(xs) if xs else None


def _hours(row: dict[str, Any]) -> float:
    delta = datetime.fromisoformat(row["closed_at"]) - datetime.fromisoformat(row["opened_at"])
    return delta.total_seconds() / 3600


def _stats(name: str, rows: list[dict[str, Any]]) -> SetupStats:
    n = len(rows)
    if n == 0:
        return SetupStats(name, 0, None, None, None, 0.0, None)
    wins = [r["pnl"] for r in rows if r["pnl"] > 0]
    losses = [-r["pnl"] for r in rows if r["pnl"] <= 0]
    win_rate = len(wins) / n
    expectancy = win_rate * (_mean(wins) or 0.0) - (1 - win_rate) * (_mean(losses) or 0.0)
    return SetupStats(
        setup=name,
        trades=n,
        win_rate=win_rate,
        avg_r=_mean([r["r_multiple"] for r in rows if r.get("r_multiple") is not None]),
        expectancy=expectancy,
        total_pnl=sum(r["pnl"] for r in rows),
        avg_hold_hours=_mean([_hours(r) for r in rows]),
    )


def setup_stats(trades: list[dict[str, Any]]) -> list[SetupStats]:
    """One row per setup, in enum order, then an ALL row. Setups with no trades are still listed."""
    by_setup: dict[str, list[dict[str, Any]]] = {s.value: [] for s in Setup}
    for t in trades:
        by_setup.setdefault(t.get("setup") or Setup.NONE.value, []).append(t)
    return [_stats(name, rows) for name, rows in by_setup.items()] + [_stats("ALL", trades)]


def view_stats(views: list[dict[str, Any]]) -> list[ViewStats]:
    """How often the Technical agent named each setup, and where the ones that did not trade stopped."""
    names = [s.value for s in Setup if s is not Setup.MACRO_ONLY]  # the agent can never answer macro_only
    out = []
    for name in names:
        rows = [v for v in views if v["setup"] == name]
        # A macro only trade on a neutral view is not this setup trading: count it under the gate.
        traded = [v for v in rows if v["status"] == TRADED and v["bias"] != Bias.NEUTRAL.value]
        filtered = Counter(
            "playbook rule" if v["bias"] == Bias.NEUTRAL.value else v["stage"]
            for v in rows if v not in traded
        )
        out.append(ViewStats(
            setup=name, seen=len(rows),
            directional=sum(v["bias"] != Bias.NEUTRAL.value for v in rows),
            traded=len(traded), filtered_at=dict(filtered),
        ))
    return out


# ---------------------------------------------------------------- rendering


def _hold(hours: float | None) -> str:
    if hours is None:
        return "-"
    return f"{hours / 24:.1f}d" if hours >= 48 else f"{hours:.1f}h"


def _num(x: float | None, fmt: str) -> str:
    return "-" if x is None else format(x, fmt)


def render(trades: list[dict[str, Any]], views: list[dict[str, Any]], account_ccy: str = "GBP") -> str:
    L: list[str] = []
    add = L.append
    bar = "=" * 92
    add(bar)
    add(f"SETUP REPORT  {len(trades)} closed trade(s), {len(views)} technical view(s) logged")
    add(bar)
    add("")
    add("CLOSED TRADES BY SETUP")
    add(f"  {'Setup':<20}{'Trades':>7}{'Win %':>8}{'Avg R':>8}{'Expectancy':>13}{'Total P&L':>13}{'Avg hold':>10}")
    for s in setup_stats(trades):
        if s.setup == "ALL":
            add("  " + "-" * 79)
        add(f"  {s.setup:<20}{s.trades:>7}"
            f"{_num(None if s.win_rate is None else s.win_rate * 100, '.0f'):>8}"
            f"{_num(s.avg_r, '+.2f'):>8}{_num(s.expectancy, '+,.2f'):>13}{s.total_pnl:>+13,.2f}"
            f"{_hold(s.avg_hold_hours):>10}")
    add(f"  Expectancy and P&L are in {account_ccy} per trade. R = P&L / initial risk (fill to stop).")
    by_path = Counter(t.get("gate_path") or "unknown" for t in trades)
    if trades:
        cut_da = sum(bool(t.get("advocate_reduced")) for t in trades)
        cut_ro = sum(bool(t.get("officer_reduced")) for t in trades)
        add("  Gate path: " + ", ".join(f"{k} {v}" for k, v in sorted(by_path.items()))
            + f" | size cut by Devil's Advocate {cut_da}, by Risk Officer {cut_ro}")

    add("")
    add("TECHNICAL VIEWS BY SETUP (every view the agent produced)")
    add(f"  {'Setup':<20}{'Seen':>6}{'Long/short':>12}{'Traded':>8}  Filtered at")
    for v in view_stats(views):
        where = ", ".join(f"{k} {n}" for k, n in sorted(v.filtered_at.items(), key=lambda kv: -kv[1])) or "-"
        if v.setup == Setup.NONE.value:
            where = "-"  # no setup, nothing to filter
        add(f"  {v.setup:<20}{v.seen:>6}{v.directional:>12}{v.traded:>8}  {where}")
    add(bar)
    return "\n".join(L)
