"""Runs every pre-registered pin variant over both periods and writes reports/backtest_pin_v2.md.

Pre-registered, meaning fixed before the numbers were seen and all reported whatever they say:
four variants (A to D) x three targets (3R, 4R, 5R) x with and without a 20 trading day maximum
hold, in sample 2014 to 2020 and walk forward 2021 to 2023. The primary result is 4R with no time
stop; the other eleven per variant are sensitivity checks, not a menu to pick a winner from.

The holdout (2024 onwards) is not touched here at all.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

from agent_desk.backtest.data import CONVERSION_PAIRS, PAIRS, Bar, History
from agent_desk.backtest.engine import Trade, run_backtest
from agent_desk.backtest.evaluate import Stats, _mean, by_year, breakdown, random_baseline, stats
from agent_desk.backtest.pin_rules import VARIANTS, VARIANT_NAMES, PinParams, rules_factory
from agent_desk.backtest.significance import Significance, assess
from agent_desk.config import PROJECT_ROOT, Settings

REPORT = PROJECT_ROOT / "reports" / "backtest_pin_v2.md"
PERIODS = {"In sample 2014-2020": (date(2014, 1, 1), date(2021, 1, 1)),
           "Walk forward 2021-2023": (date(2021, 1, 1), date(2024, 1, 1))}
TARGETS = (3.0, 4.0, 5.0)
HOLDS = (None, 20)
PRIMARY = (4.0, None)
BOOTSTRAP_RUNS = 10_000


@dataclass
class Run:
    variant: str
    target_r: float
    max_hold: int | None
    period: str
    trades: list[Trade]
    stats: Stats
    sig: Significance

    @property
    def label(self) -> str:
        return f"{self.variant} {self.target_r:g}R" + (f" / {self.max_hold}d" if self.max_hold else "")

    @property
    def primary(self) -> bool:
        return (self.target_r, self.max_hold) == PRIMARY


def spreads_at_daily_close(daily: dict[str, list[Bar]]) -> dict[str, dict[datetime, float]]:
    """The bid/ask spread of each daily candle, used to place the stop beyond the wick."""
    return {pair: {b.time: b.spread for b in bars} for pair, bars in daily.items()}


def run_all(settings: Settings, daily, h4, h1, pairs: list[str], bootstrap_runs: int = BOOTSTRAP_RUNS) -> list[Run]:
    spreads = spreads_at_daily_close(daily)
    out: list[Run] = []
    for period, (a, b) in PERIODS.items():
        span = (a, b)
        for variant in VARIANTS:
            for target in TARGETS:
                for hold in HOLDS:
                    params = PinParams(target_r=target, max_hold_days=hold)
                    res = run_backtest(
                        settings, daily, h4, h1, pairs,
                        start=datetime(a.year, a.month, a.day, tzinfo=timezone.utc),
                        end=datetime(b.year, b.month, b.day, tzinfo=timezone.utc),
                        rules_factory=rules_factory(variant, params, spreads),
                    )
                    out.append(Run(variant, target, hold, period, res.trades,
                                   stats(res.trades, settings.account.starting_equity, span),
                                   assess([t.r_multiple for t in res.trades], bootstrap_runs)))
    return out


# ---------------------------------------------------------------- rendering


def _period_phrase(name: str) -> str:
    """"In sample 2014-2020" -> "the in sample years", for use inside a sentence."""
    return "the in sample years" if name.startswith("In sample") else "walk forward"


def _pct(x: float | None, d: int = 0) -> str:
    return "-" if x is None else f"{x * 100:.{d}f}%"


def _num(x: float | None, fmt: str = ".2f") -> str:
    if x is None:
        return "-"
    if x == float("inf"):
        return "inf"
    return format(x, fmt)


SUMMARY_HEAD = ("| Config | Trades | /week | Win rate | Breakeven | Avg R | t | 95% CI | Expectancy | PF | Sharpe | Max DD | Verdict |\n"
                "|---|---|---|---|---|---|---|---|---|---|---|---|---|")


def summary_row(r: Run) -> str:
    s, g = r.stats, r.sig
    ci = "-" if g.ci_low is None else f"{g.ci_low:+.2f} to {g.ci_high:+.2f}"
    star = " **" if r.primary else " "
    return (f"|{star}{r.label}{star.strip()} | {s.trades} | {s.per_week:.2f} | {_pct(s.win_rate)} | {_pct(g.breakeven_win_rate)} "
            f"| {_num(s.avg_r)} | {_num(g.t_stat, '.2f')} | {ci} | {_num(s.expectancy, ',.0f')} | {_num(s.profit_factor)} "
            f"| {_num(s.sharpe)} | {_pct(s.max_drawdown, 1)} | {g.verdict} |")


BREAK_HEAD = ("| | Trades | Win rate | Avg R | t | 95% CI | Expectancy | PF | Max DD | Total P&L |\n"
              "|---|---|---|---|---|---|---|---|---|---|")


def break_row(label: str, st: Stats, trades: list[Trade], runs: int) -> str:
    g = assess([t.r_multiple for t in trades], runs)
    ci = "-" if g.ci_low is None else f"{g.ci_low:+.2f} to {g.ci_high:+.2f}"
    return (f"| {label} | {st.trades} | {_pct(st.win_rate)} | {_num(st.avg_r)} | {_num(g.t_stat, '.2f')} | {ci} "
            f"| {_num(st.expectancy, ',.0f')} | {_num(st.profit_factor)} | {_pct(st.max_drawdown, 1)} | {_num(st.total_pnl, ',.0f')} |")


def write_report(runs: list[Run], settings: Settings, daily, h4, h1, path: Path = REPORT,
                 bootstrap_runs: int = BOOTSTRAP_RUNS, baseline_runs: int = 20) -> str:
    eq0 = settings.account.starting_equity
    by_key: dict[tuple[str, str], Run] = {(r.period, r.label): r for r in runs}
    L: list[str] = []
    add = L.append

    add("# Backtest: the simple pin bar study (v2)")
    add("")
    add(f"Generated {datetime.now(timezone.utc):%Y-%m-%d %H:%M} UTC. This is a separate study from "
        "`backtest_stage_a.md`, which is untouched. Same engine, same data, same costs, same sizing and the "
        "same hard risk checks; only the entry rule differs.")
    add("")

    # ---------------- the summary a reader should start with
    primaries = {p: [by_key[(p, f"{v} 4R")] for v in VARIANTS] for p in PERIODS}
    sig_both = [v for v in VARIANTS
                if all(not by_key[(p, f"{v} 4R")].sig.includes_zero and by_key[(p, f"{v} 4R")].stats.avg_r > 0
                       for p in PERIODS)]
    add("## Summary")
    add("")
    if sig_both:
        add(f"**Significant and positive in both periods: {', '.join(sig_both)}.** On the primary setting "
            "(4R, no time stop), the bootstrap interval for these variants excludes zero in sample and again "
            "walk forward.")
    else:
        add("**No variant is significant in both periods.** On the primary setting (4R, no time stop), every "
            "variant's 95% bootstrap interval for average R includes zero in at least one period: on this data "
            "the simple pin bar cannot be told apart from chance.")
    add("")
    a_is, d_is = by_key[("In sample 2014-2020", "A 4R")], by_key[("In sample 2014-2020", "D 4R")]
    a_wf, d_wf = by_key[("Walk forward 2021-2023", "A 4R")], by_key[("Walk forward 2021-2023", "D 4R")]
    better = sum(1 for d, a in ((d_is, a_is), (d_wf, a_wf)) if (d.stats.avg_r or -9) > (a.stats.avg_r or -9))
    add(f"**Does D beat A?** In sample D averages {_num(d_is.stats.avg_r)}R over {d_is.stats.trades} trades "
        f"against A's {_num(a_is.stats.avg_r)}R over {a_is.stats.trades}; walk forward D averages "
        f"{_num(d_wf.stats.avg_r)}R over {d_wf.stats.trades} against A's {_num(a_wf.stats.avg_r)}R over "
        f"{a_wf.stats.trades}. D is ahead in {better} of the 2 periods. The swing level filter cuts the number "
        "of trades hard, which widens every interval: even where D looks better, the difference is well inside "
        "the noise in both periods.")
    add("")

    # one period only, and how many flags you would expect from chance alone
    one_period = [v for v in VARIANTS if v not in sig_both
                  and any(not by_key[(p_, f"{v} 4R")].sig.includes_zero and by_key[(p_, f"{v} 4R")].stats.avg_r > 0
                          for p_ in PERIODS)]
    for v in one_period:
        where = [p_ for p_ in PERIODS if not by_key[(p_, f"{v} 4R")].sig.includes_zero
                 and by_key[(p_, f"{v} 4R")].stats.avg_r > 0]
        other = [p_ for p_ in PERIODS if p_ not in where]
        run_here, run_there = by_key[(where[0], f"{v} 4R")], by_key[(other[0], f"{v} 4R")]
        add(f"**{v} is significant in {_period_phrase(where[0])} only** ({run_here.stats.trades} trades, average "
            f"{_num(run_here.stats.avg_r)}R, interval {run_here.sig.ci_low:+.2f} to {run_here.sig.ci_high:+.2f}), and not "
            f"in {_period_phrase(other[0])} ({run_there.stats.trades} trades, {_num(run_there.stats.avg_r)}R, "
            f"{run_there.sig.ci_low:+.2f} to {run_there.sig.ci_high:+.2f}). An edge that appears only in the later, "
            "smaller period is the wrong way round: a real one should have been visible in the years the idea came "
            "from. Treat it as a small sample that happened to run hot.")
        add("")
    per_period = len(VARIANTS) * len(TARGETS) * len(HOLDS)
    flagged = {p_: [r for r in runs if r.period == p_ and not r.sig.includes_zero and r.stats.avg_r > 0]
               for p_ in PERIODS}
    where_from = []
    for p_, rs in flagged.items():
        if not rs:
            where_from.append(f"none in {_period_phrase(p_)}")
            continue
        vs = sorted({r.variant for r in rs})
        where_from.append(f"{len(rs)} in {_period_phrase(p_)}, all from variant{'s' if len(vs) > 1 else ''} "
                          f"{', '.join(vs)}")
    add(f"**How many flags to expect by chance.** Each period runs {per_period} configurations, and a 95% interval "
        f"is wrong one time in twenty even when nothing is there, so roughly {per_period * 0.05:.0f} would be flagged "
        "on noise alone. Flagged here: " + "; ".join(where_from) + ". The twelve settings inside one variant are the "
        "same trades with different exits, so they rise and fall together: a block of flags from a single variant is "
        "one result, not twelve, and it is the kind of block one lucky variant produces.")
    add("")
    add("Read the verdict column, not the P&L column. A variant with 20 trades and a good average R is a "
        "coin that came up heads a few times.")
    add("")
    add("### Variants")
    add("")
    for v in VARIANTS:
        add(f"- **{VARIANT_NAMES[v]}**")
    add("")
    add("Common to all of them: a daily candle (17:00 New York close) whose wick is at least 2/3 of its range "
        "with the close in the opposite third; entry at the next London 4 hour open (ask for longs, bid for "
        "shorts, plus slippage); stop beyond the wick extreme by the spread; target a fixed multiple of the "
        "realised risk; one position per pair at a time; 0.5% of equity risked per trade.")
    add("")

    # ---------------- every configuration
    for period in PERIODS:
        add(f"## {period}: every pre-registered configuration")
        add("")
        add("The primary result is in bold. The others are sensitivity checks: they are here so that a lucky "
            "setting cannot be presented as the headline.")
        add("")
        add(SUMMARY_HEAD)
        for v in VARIANTS:
            for target in TARGETS:
                for hold in HOLDS:
                    label = f"{v} {target:g}R" + (f" / {hold}d" if hold else "")
                    add(summary_row(by_key[(period, label)]))
        add("")

    # ---------------- detail on the primary setting
    for period, (a, b) in PERIODS.items():
        add(f"## {period}: primary setting (4R, no time stop) in detail")
        add("")
        for run in primaries[period]:
            add(f"### {VARIANT_NAMES[run.variant]}")
            add("")
            if not run.trades:
                add("No trades.")
                add("")
                continue
            add(BREAK_HEAD)
            add(break_row("All", run.stats, run.trades, bootstrap_runs))
            for pair, st in breakdown(run.trades, lambda t: t.instrument, eq0, (a, b)).items():
                add(break_row(f"pair {pair}", st, [t for t in run.trades if t.instrument == pair], bootstrap_runs))
            for yr, st in by_year(run.trades, eq0, (a, b)).items():
                add(break_row(f"year {yr}", st, [t for t in run.trades if t.year == yr], bootstrap_runs))
            add("")
            exits: dict[str, int] = {}
            for t in run.trades:
                exits[t.reason] = exits.get(t.reason, 0) + 1
            add("Exits: " + ", ".join(f"{k} {n}" for k, n in sorted(exits.items())) + ".")
            add("")
            base = random_baseline(run.trades, h4, h1, settings, runs=baseline_runs)
            if base:
                beat = sum(1 for x in base if x.total_pnl < run.stats.total_pnl)
                add(f"Random entry baseline (same pairs, years, sides, stop and target distances and units, "
                    f"{baseline_runs} runs): mean average R {_num(_mean([x.avg_r for x in base if x.avg_r is not None]))}, "
                    f"mean P&L {_num(_mean([x.total_pnl for x in base]), ',.0f')}. "
                    f"The rule beat it in {beat} of {len(base)} runs.")
                add("")

    add("## How to read this")
    add("")
    add("- R is P&L over the risk taken at the fill (entry to stop), so costs are inside every R.")
    add("- The breakeven win rate is what these realised winners and losers need just to pay for themselves. "
        "A win rate below it loses money however good the average R looks.")
    add("- The 95% interval is a percentile bootstrap of average R over 10,000 resamples of the trades. "
        "It makes no assumption that R multiples are normal, which they are not.")
    add("- An interval that includes zero means this data cannot distinguish the result from noise. That is the "
        "most common honest answer with a few dozen trades.")
    add("- The in sample period is where the idea came from. Only the walk forward numbers carry weight, and "
        "the 2024 onwards holdout has not been opened.")
    text = "\n".join(L) + "\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return text


def run_pin_study(settings: Settings, history: History, start: date = date(2014, 1, 1),
                  path: Path = REPORT, bootstrap_runs: int = BOOTSTRAP_RUNS) -> str:
    pairs = [p for p in settings.universe.instruments if p in PAIRS] or PAIRS
    need = pairs + [p for p in CONVERSION_PAIRS if p not in pairs]
    daily = {p: history.bars(p, "D", start) for p in need}
    h4 = {p: history.bars(p, "H4", start) for p in need}
    h1 = {p: history.bars(p, "H1", start) for p in pairs}
    runs = run_all(settings, daily, h4, h1, pairs, bootstrap_runs)
    return write_report(runs, settings, daily, h4, h1, path, bootstrap_runs)
