"""Honest evaluation: fixed periods, a sealed holdout, a random entry baseline, overfitting checks.

- In sample 2014 to 2020: where the rules were written and tuned.
- Walk forward 2021 to 2023: run year by year with the rules fixed. Nothing was tuned here.
- Holdout 2024 onwards: sealed. Only runs with --use-holdout, and every use is logged to
  reports/holdout_uses.log and the event log, so a peek can never be quietly forgotten.

Metrics are plain functions over Trade lists, so they are tested without market data.
"""

from __future__ import annotations

import math
import random
import statistics
from collections import Counter, defaultdict
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

from agent_desk.backtest.data import CONVERSION_PAIRS, PAIRS, Bar, History
from agent_desk.backtest.engine import Result, Trade, resolve_exit, run_backtest
from agent_desk.backtest.rules import RuleParams
from agent_desk.config import PROJECT_ROOT, Settings
from agent_desk.fx import pip_size, quote_to_account_rate
from agent_desk.schemas import Quote, Side

REPORT = PROJECT_ROOT / "reports" / "backtest_stage_a.md"
HOLDOUT_LOG = PROJECT_ROOT / "reports" / "holdout_uses.log"
PERIODS = {
    "in_sample": (date(2014, 1, 1), date(2021, 1, 1)),
    "walk_forward": (date(2021, 1, 1), date(2024, 1, 1)),
    "holdout": (date(2024, 1, 1), None),
}
TRADING_DAYS = 252


# ---------------------------------------------------------------- metrics


@dataclass(frozen=True)
class Stats:
    trades: int
    per_week: float
    win_rate: float | None
    avg_r: float | None
    expectancy: float | None     # account currency per trade
    profit_factor: float | None  # gross profit / gross loss
    sharpe: float | None         # annualised, from daily equity changes
    max_drawdown: float | None   # fraction of the equity peak
    total_pnl: float
    total_r: float


def _mean(xs):
    return sum(xs) / len(xs) if xs else None


def equity_curve(trades: list[Trade], start_equity: float) -> list[tuple[datetime, float]]:
    out, eq = [], start_equity
    for t in sorted(trades, key=lambda t: t.exit_time):
        eq += t.pnl
        out.append((t.exit_time, eq))
    return out


def max_drawdown(curve: list[tuple[datetime, float]], start_equity: float) -> float | None:
    if not curve:
        return None
    peak, worst = start_equity, 0.0
    for _, v in curve:
        peak = max(peak, v)
        worst = min(worst, v / peak - 1)
    return worst


def sharpe(trades: list[Trade], start_equity: float, span: tuple[date, date] | None = None) -> float | None:
    """Annualised Sharpe of daily P&L as a share of starting equity, flat days included (no risk free rate)."""
    if not trades:
        return None
    by_day: dict[date, float] = defaultdict(float)
    for t in trades:
        by_day[t.exit_time.date()] += t.pnl
    first, last = (span[0], span[1]) if span else (min(by_day), max(by_day))
    days, d = [], first
    while d <= last:
        if d.weekday() < 5:
            days.append(by_day.get(d, 0.0) / start_equity)
        d += timedelta(days=1)
    if len(days) < 2:
        return None
    sd = statistics.pstdev(days)
    return (statistics.mean(days) / sd) * math.sqrt(TRADING_DAYS) if sd else None


def stats(trades: list[Trade], start_equity: float, span: tuple[date, date]) -> Stats:
    n = len(trades)
    weeks = max((span[1] - span[0]).days / 7, 1e-9)
    wins = [t.pnl for t in trades if t.pnl > 0]
    losses = [-t.pnl for t in trades if t.pnl <= 0]
    gross_loss = sum(losses)
    return Stats(
        trades=n, per_week=n / weeks,
        win_rate=len(wins) / n if n else None,
        avg_r=_mean([t.r_multiple for t in trades]),
        expectancy=_mean([t.pnl for t in trades]),
        profit_factor=(sum(wins) / gross_loss) if gross_loss else (math.inf if wins else None),
        sharpe=sharpe(trades, start_equity, span),
        max_drawdown=max_drawdown(equity_curve(trades, start_equity), start_equity),
        total_pnl=sum(t.pnl for t in trades), total_r=sum(t.r_multiple for t in trades),
    )


def breakdown(trades: list[Trade], key: Callable[[Trade], Any], start_equity: float, span) -> dict[Any, Stats]:
    groups: dict[Any, list[Trade]] = defaultdict(list)
    for t in trades:
        groups[key(t)].append(t)
    return {k: stats(v, start_equity, span) for k, v in sorted(groups.items(), key=lambda kv: str(kv[0]))}


def by_year(trades: list[Trade], start_equity: float, span: tuple[date, date]) -> dict[int, Stats]:
    """Per calendar year, each year measured over its own weeks (clipped to the period)."""
    out = {}
    for yr in range(span[0].year, (span[1] - timedelta(days=1)).year + 1):
        a, b = max(span[0], date(yr, 1, 1)), min(span[1], date(yr + 1, 1, 1))
        out[yr] = stats([t for t in trades if t.year == yr], start_equity, (a, b))
    return out


# ---------------------------------------------------------------- random entry baseline


def random_baseline(trades: list[Trade], h4: dict[str, list[Bar]], h1: dict[str, list[Bar]], settings: Settings,
                    runs: int = 20, seed: int = 0) -> list[Stats] | None:
    """Each real trade is replaced by a trade entered at a random 4 hour open in the same pair and year,
    same side, same stop and target distances, same units. Repeated `runs` times; one Stats per run."""
    if not trades:
        return None
    rng = random.Random(seed)
    h1_times = {p: [b.time for b in bars] for p, bars in h1.items()}
    out = []
    years = (min(t.entry_time.date() for t in trades), max(t.exit_time.date() for t in trades))
    for _ in range(runs):
        fake: list[Trade] = []
        for t in trades:
            bars = h4[t.instrument]
            year_bars = [i for i, b in enumerate(bars) if b.time.year == t.entry_time.year]
            if not year_bars:
                continue
            i = rng.choice(year_bars)
            b = bars[i]
            slip = settings.execution.slippage_pips * pip_size(t.instrument)
            entry = b.ask[0] + slip if t.side is Side.LONG else b.bid[0] - slip
            stop = entry - t.side.sign * abs(t.entry - t.stop)
            target = entry + t.side.sign * abs(t.target - t.entry)
            from bisect import bisect_left
            j = bisect_left(h1_times[t.instrument], b.time)
            if j >= len(h1[t.instrument]):
                continue
            k, exit_px, reason = resolve_exit(t.side, stop, target, h1[t.instrument], j, slip)
            conv = t.initial_risk / (abs(t.entry - t.stop) * t.units)
            pnl = (exit_px - entry) * t.units * t.side.sign * conv
            fake.append(replace(t, signal_time=b.time, entry_time=b.time, exit_time=h1[t.instrument][k].time, entry=entry,
                                exit=exit_px, stop=stop, target=target, pnl=pnl, r_multiple=pnl / t.initial_risk, reason=reason))
        out.append(stats(fake, settings.account.starting_equity, years))
    return out


# ---------------------------------------------------------------- overfitting checks


def sensitivity(run: Callable[[RuleParams], list[Trade]], base: RuleParams, start_equity: float, span) -> dict[str, list[tuple[float, Stats]]]:
    grids = {
        "wick_ratio": [0.6, 0.65, 2 / 3, 0.7, 0.75],
        "atr_buffer": [0.1, 0.2, 0.3],
        "max_stop_atr": [1.0, 1.25, 1.5, 2.0],
        "min_rr": [1.5, 2.0, 2.5, 3.0],
    }
    out = {}
    for name, values in grids.items():
        out[name] = [(v, stats(run(replace(base, **{name: v})), start_equity, span)) for v in values]
    return out


def monte_carlo(trades: list[Trade], start_equity: float, runs: int = 1000, seed: int = 0) -> dict[str, float] | None:
    """Reshuffle the order of the trades' P&L: the drawdown the same trades could have produced."""
    if len(trades) < 5:
        return None
    rng = random.Random(seed)
    pnls = [t.pnl for t in trades]
    dds = []
    for _ in range(runs):
        rng.shuffle(pnls)
        eq, peak, worst = start_equity, start_equity, 0.0
        for p in pnls:
            eq += p
            peak = max(peak, eq)
            worst = min(worst, eq / peak - 1)
        dds.append(worst)
    dds.sort()
    pick = lambda q: dds[min(int(q * runs), runs - 1)]  # noqa: E731
    return {"median": pick(0.5), "p95": pick(0.05), "p99": pick(0.01), "worst": dds[0], "runs": runs}


# ---------------------------------------------------------------- the stage A run


def log_holdout_use(reason: str, log_path: Path = HOLDOUT_LOG, event_log=None) -> None:
    log_path.parent.mkdir(parents=True, exist_ok=True)
    line = f"{datetime.now(timezone.utc).isoformat()} holdout 2024+ evaluated: {reason}\n"
    with log_path.open("a", encoding="utf-8") as fh:
        fh.write(line)
    if event_log is not None:
        event_log.log(type="backtest_holdout_used", payload={"reason": reason})


def _pct(x: float | None, digits: int = 1) -> str:
    return "-" if x is None else f"{x * 100:.{digits}f}%"


def _num(x: float | None, fmt: str = ".2f") -> str:
    if x is None:
        return "-"
    if x == math.inf:
        return "inf"
    return format(x, fmt)


def stats_row(label: str, s: Stats) -> str:
    return (f"| {label} | {s.trades} | {s.per_week:.2f} | {_pct(s.win_rate, 0)} | {_num(s.avg_r)} | {_num(s.expectancy, ',.0f')} "
            f"| {_num(s.profit_factor)} | {_num(s.sharpe)} | {_pct(s.max_drawdown)} | {_num(s.total_pnl, ',.0f')} |")


HEADER = ("| | Trades | Per week | Win rate | Avg R | Expectancy | Profit factor | Sharpe | Max drawdown | Total P&L |\n"
          "|---|---|---|---|---|---|---|---|---|---|")


def run_stage_a(settings: Settings, history: History, start: date = date(2014, 1, 1), use_holdout: bool = False,
                grids: bool = False, event_log=None, report_path: Path = REPORT, today: date | None = None) -> str:
    today = today or datetime.now(timezone.utc).date()
    pairs = [p for p in settings.universe.instruments if p in PAIRS] or PAIRS
    need = pairs + [p for p in CONVERSION_PAIRS if p not in pairs] + [p for p in ("GBP_USD",) if p not in pairs]
    daily = {p: history.bars(p, "D", start) for p in need}
    h4 = {p: history.bars(p, "H4", start) for p in need}
    h1 = {p: history.bars(p, "H1", start) for p in pairs}
    eq0 = settings.account.starting_equity
    base = RuleParams(max_stop_atr=settings.risk.max_stop_atr, min_rr=settings.risk.min_reward_to_risk)

    def dt(d: date) -> datetime:
        return datetime(d.year, d.month, d.day, tzinfo=timezone.utc)

    def run(params: RuleParams, span: tuple[date, date]) -> Result:
        return run_backtest(settings, daily, h4, h1, pairs, params, dt(span[0]), dt(span[1]))

    L: list[str] = []
    add = L.append
    add("# Backtest stage A: the playbook as mechanical rules")
    add("")
    add(f"Generated {datetime.now(timezone.utc):%Y-%m-%d %H:%M} UTC. Pairs {', '.join(pairs)}. OANDA practice bid/ask candles, "
        f"daily cut at 17:00 New York. Account {settings.account.currency}, starting equity {eq0:,.0f}, risk per trade "
        f"{settings.risk.max_risk_per_trade_pct}%, slippage {settings.execution.slippage_pips} pips, minimum R:R "
        f"{settings.risk.min_reward_to_risk}, maximum stop {settings.risk.max_stop_atr} x daily ATR.")
    add("")
    add("The rules are the strictest literal reading of `config/playbook.md` (see `agent_desk/backtest/rules.py`). "
        "Decisions use completed bars only; entry at the next London or New York 4 hour open, ask for longs, bid for "
        "shorts, plus slippage; stops and targets resolved on 1 hour bars with the stop assumed first when both are hit "
        "in one bar. Sizing and hard risk checks are the live desk's own code. The consensus gate is assumed to agree "
        "(full size): this measures the technical rules alone, so the live desk, which needs macro agreement too, "
        "would take a subset of these trades.")
    add("")

    results: dict[str, Result] = {}
    spans: dict[str, tuple[date, date]] = {}
    for name, (a, b) in PERIODS.items():
        if name == "holdout":
            if not use_holdout:
                add("## Holdout 2024 onwards: sealed")
                add("")
                add("Not evaluated. Run with `--use-holdout` to open it; every use is logged in `reports/holdout_uses.log`.")
                add("")
                continue
            log_holdout_use("python -m agent_desk.backtest run --use-holdout", event_log=event_log)
        b = b or today + timedelta(days=1)
        spans[name] = (a, b)
        results[name] = run(base, (a, b))

    for name, res in results.items():
        a, b = spans[name]
        title = {"in_sample": "In sample 2014 to 2020", "walk_forward": "Walk forward 2021 to 2023 (rules fixed)",
                 "holdout": f"Holdout 2024 to {b}"}[name]
        add(f"## {title}")
        add("")
        s = stats(res.trades, eq0, (a, b))
        add(HEADER)
        add(stats_row("All setups", s))
        for setup, st in breakdown(res.trades, lambda t: t.setup.value, eq0, (a, b)).items():
            add(stats_row(f"setup {setup}", st))
        for pair, st in breakdown(res.trades, lambda t: t.instrument, eq0, (a, b)).items():
            add(stats_row(f"pair {pair}", st))
        if name == "walk_forward":
            for yr, st in by_year(res.trades, eq0, (a, b)).items():
                add(stats_row(f"year {yr}", st))
        add("")
        exits = Counter(t.reason for t in res.trades)
        rej = Counter(x.why.split(" (")[0].split(":")[0] for x in res.rejected)
        add(f"Signals {len(res.signals)}, traded {len(res.trades)}. Exits: " + ", ".join(f"{k} {v}" for k, v in exits.items())
            + ". Signals not traded: " + (", ".join(f"{k} {v}" for k, v in rej.most_common(6)) or "none") + ".")
        add("")
        if name == "in_sample":
            add("By year (in sample):")
            add("")
            add(HEADER)
            for yr, st in by_year(res.trades, eq0, (a, b)).items():
                add(stats_row(f"year {yr}", st))
            add("")
        baseline = random_baseline(res.trades, h4, h1, settings)
        if baseline:
            add("Random entry baseline (same pairs, years, sides, stop and target distances and units; 20 runs):")
            add("")
            add("| | Avg R | Win rate | Expectancy | Total P&L |")
            add("|---|---|---|---|---|")
            add(f"| Rules | {_num(s.avg_r)} | {_pct(s.win_rate, 0)} | {_num(s.expectancy, ',.0f')} | {_num(s.total_pnl, ',.0f')} |")
            avg_r = [b.avg_r for b in baseline if b.avg_r is not None]
            pnl = [b.total_pnl for b in baseline]
            add(f"| Random, mean | {_num(_mean(avg_r))} | {_pct(_mean([b.win_rate for b in baseline if b.win_rate is not None]), 0)} "
                f"| {_num(_mean([b.expectancy for b in baseline if b.expectancy is not None]), ',.0f')} | {_num(_mean(pnl), ',.0f')} |")
            add(f"| Random, best of 20 | {_num(max(avg_r))} | | | {_num(max(pnl), ',.0f')} |")
            beat = sum(1 for b in baseline if b.total_pnl < s.total_pnl)
            add(f"\nThe rules beat the random baseline in {beat} of {len(baseline)} runs.")
            add("")

    if grids and "in_sample" in results:
        a, b = spans["in_sample"]
        add("## Overfitting checks (in sample only)")
        add("")
        add("Each parameter is varied on its own with the others at their playbook values. Stable results across the "
            "row mean the edge does not depend on one lucky setting.")
        add("")
        grid = sensitivity(lambda p: run(p, (a, b)).trades, base, eq0, (a, b))
        for name, rows in grid.items():
            add(f"**{name}**")
            add("")
            add(HEADER)
            for v, st in rows:
                add(stats_row(f"{name} = {v:.3g}", st))
            add("")
        mc = monte_carlo(results["in_sample"].trades, eq0)
        if mc:
            add("**Monte Carlo** (the same trades in 1000 random orders): maximum drawdown median "
                f"{_pct(mc['median'])}, 95th percentile {_pct(mc['p95'])}, 99th percentile {_pct(mc['p99'])}, worst {_pct(mc['worst'])}.")
            add("")

    add("## How to read this")
    add("")
    add("- Expectancy and P&L are in account currency per trade; R is P&L over the risk at entry (fill to stop).")
    add("- Sharpe uses daily P&L over starting equity, flat days included, no risk free rate. Max drawdown is from the equity peak.")
    add("- A stop hit and a target hit inside the same 1 hour bar is counted as a stop. Spread, slippage and the 1.5 x ATR maximum stop are all applied.")
    add("- The in sample period is where the rules were written. Only the walk forward and (once opened) holdout numbers say anything about the future.")
    text = "\n".join(L) + "\n"
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(text, encoding="utf-8")
    return text
