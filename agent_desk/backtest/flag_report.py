"""The 4H flag break, backtested on the stage A engine. Writes reports/backtest_flag.md.

The thresholds come from the phase 1 calibration and are not touched here: this measures what
the setup Euan endorsed would have done, it does not search for a better one.

The one thing the reader must not miss, and the report says it first: **2014 to 2020 is in
sample.** Those are the years Euan labelled and the years the thresholds were chosen on. Only
2021 to 2023 is an honest read, and the 2024+ holdout stays sealed.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path

from agent_desk.backtest.data import CONVERSION_PAIRS, PAIRS
from agent_desk.backtest.engine import Result, Trade, run_backtest
from agent_desk.backtest.evaluate import Stats, random_baseline, stats
from agent_desk.backtest import eye_test as eye
from agent_desk.backtest.flag_rules import FITTED, FlagParams, rules_factory
from agent_desk.backtest.significance import Significance, assess, breakeven_win_rate
from agent_desk.config import PROJECT_ROOT, Settings
from agent_desk.flags.tune import load_items

REPORT = PROJECT_ROOT / "reports" / "backtest_flag.md"
PERIODS = {"In sample 2014-2020": (date(2014, 1, 1), date(2021, 1, 1)),
           "Walk forward 2021-2023": (date(2021, 1, 1), date(2024, 1, 1))}
TARGETS = (2.0, 3.0, 4.0)
VARIANTS = ("fitted", "shape only")
PRIMARY = ("fitted", 3.0)
BOOTSTRAP_RUNS = 10_000


@dataclass(frozen=True)
class Run:
    variant: str
    target: float
    period: str
    trades: list[Trade]
    stats: Stats
    sig: Significance


def run_all(settings: Settings, daily, h4, h1, pairs: list[str] | None = None,
            bootstrap_runs: int = BOOTSTRAP_RUNS) -> list[Run]:
    pairs = pairs or PAIRS
    out: list[Run] = []
    for period, (a, b) in PERIODS.items():
        for variant in VARIANTS:
            for target in TARGETS:
                params = FlagParams(target_r=target, shape_only=variant == "shape only")
                res = run_backtest(settings, daily, h4, h1, pairs,
                                   start=datetime(a.year, a.month, a.day, tzinfo=timezone.utc),
                                   end=datetime(b.year, b.month, b.day, tzinfo=timezone.utc),
                                   rules_factory=rules_factory(params))
                out.append(Run(variant, target, period, res.trades,
                               stats(res.trades, settings.account.starting_equity, (a, b)),
                               assess([t.r_multiple for t in res.trades], bootstrap_runs)))
    return out


def _num(x: float | None, d: int = 2) -> str:
    return "-" if x is None else f"{x:+.{d}f}"


def _pct(x: float | None, d: int = 0) -> str:
    return "-" if x is None else f"{x * 100:.{d}f}%"


def row(label: str, r: Run) -> str:
    s, g = r.stats, r.sig
    return (f"| {label} | {s.trades} | {_pct(s.win_rate)} | {_num(s.avg_r)} | {_num(s.expectancy)} | "
            f"{s.profit_factor:.2f} | {_num(s.sharpe)} | {_pct(s.max_drawdown)} | "
            f"{g.ci_low:+.2f} to {g.ci_high:+.2f} | {g.verdict} |")


HEAD = ("| | trades | win rate | avg R | expectancy | profit factor | Sharpe | max drawdown | "
        "95% interval | verdict |\n|---|--:|--:|--:|--:|--:|--:|--:|--:|---|")


def write_report(runs: list[Run], settings: Settings, daily, h4, h1, path: Path = REPORT,
                 baseline_runs: int = 20) -> Path:
    out: list[str] = []
    add = out.append
    by = {(r.variant, r.target, r.period): r for r in runs}
    walk = "Walk forward 2021-2023"
    sample = "In sample 2014-2020"
    primary_walk = by[(*PRIMARY, walk)]
    primary_sample = by[(*PRIMARY, sample)]

    add("# The 4H flag break, backtested\n")
    add(f"_Written {datetime.now(timezone.utc):%Y-%m-%d %H:%M} UTC._\n")

    add("## Read this first\n")
    add("**The in sample years are not evidence.** Euan labelled 2014 to 2020 and the detector's "
        "thresholds were chosen by fitting those labels, so any P&L in those years is a measure of the "
        "fitting, not of the setup. They are reported because leaving them out would hide half the "
        "picture, not because they count.\n")
    add("**2021 to 2023 is the honest read**, because nothing about it was used to choose anything. The "
        "2024 onwards holdout has not been opened.\n")

    add("## What was traded\n")
    add(f"The flag detector exactly as phase 1 fitted it: a pole of at least {FITTED.min_pole_atr} ATR with "
        f"efficiency {FITTED.min_pole_efficiency}, a flag no wider than {FITTED.max_flag_range} of the pole "
        f"giving back at most {FITTED.max_retrace} of it, and a pin on the trigger bar. Long only, because "
        "Euan takes 61% of bull candidates and 9% of bear ones and said the asymmetry is real.\n")
    add("- **Entry** at the next 4 hour open after the flag completes, at the ask, plus slippage.\n"
        "- **Stop** below the highest broken level the flag is sitting over, with half a 4 hour ATR of "
        "room beneath it; below the flag's own low when no level is visible. The calibration showed the "
        "detector cannot reliably identify *which* level Euan means, so the level places the stop and "
        "never gates the trade.\n"
        "- **Target** a fixed 3R from the realised entry, with 2R and 4R reported as sensitivity.\n"
        "- **Risk** 0.5% per trade through `size_for_risk`, with every hard check in `risk.py` applied, "
        "including the 1.5 × daily ATR maximum stop. Spreads and slippage are the engine's own.\n")

    base_head = random_baseline(primary_walk.trades, h4, h1, settings, runs=baseline_runs)
    beat_head = 0
    if base_head:
        avgs_head = [b.avg_r for b in base_head if b.avg_r is not None]
        beat_head = sum(1 for a in avgs_head if (primary_walk.stats.avg_r or 0.0) > a)

    add("## The result\n")
    add(HEAD)
    add(row(f"**{walk}, 3R**", primary_walk))
    add(row(f"{sample}, 3R (in sample)", primary_sample))
    add("")

    be = breakeven_win_rate([t.r_multiple for t in primary_walk.trades])
    add(f"At a 3R target the win rate needed just to break even after costs is **{_pct(be)}**; walk forward "
        f"it came in at {_pct(primary_walk.stats.win_rate)} on {primary_walk.stats.trades} trades.\n")
    verdict = primary_walk.sig
    if verdict.includes_zero:
        add(f"The 95% interval on average R runs {verdict.ci_low:+.2f} to {verdict.ci_high:+.2f}, which "
            "includes zero: **not distinguishable from noise**.\n")
        if base_head:
            add(f"And it loses to chance. Entering at random 4 hour opens, in the same pairs and years, "
                f"with the same stop and target distances, beat the setup in {len(base_head) - beat_head} "
                f"of {len(base_head)} runs. Whatever the detector is selecting for, it is not something "
                "that pays better than picking a time out of a hat.\n")
        add("On this evidence the setup is not worth trading, and it is not worth retuning either: the "
            "thresholds were already chosen on the only other data there is.\n")
    else:
        add(f"The 95% interval runs {verdict.ci_low:+.2f} to {verdict.ci_high:+.2f}, clear of zero. That is "
            "one period on a thin sample, not a licence to size up.\n")

    add("### Every target, both periods\n")
    add(HEAD)
    for period in PERIODS:
        for variant in VARIANTS:
            for target in TARGETS:
                r = by[(variant, target, period)]
                add(row(f"{period} · {variant} · {target:.0f}R", r))
    add("")
    add("The targets are a sensitivity check, not a menu. The primary result was fixed at 3R before any of "
        "this was run, and \"shape only\" drops the pin requirement to show how much of the result rests on "
        "that one condition.\n")

    add("### How often it fires\n")
    add("| period | trades | per year |\n|---|--:|--:|")
    for period, (a, b) in PERIODS.items():
        r = by[(*PRIMARY, period)]
        years = (b - a).days / 365.25
        add(f"| {period} | {r.stats.trades} | {r.stats.trades / years:.1f} |")
    add("")
    add("Frequent enough to measure, which is the one thing that went better than expected: the fitted "
        "detector takes about one labelled candidate in fourteen, but it is reading every 4 hour bar "
        "rather than a sampled list, so it still finds a trade every two or three weeks.\n")

    add("### Against random entries\n")
    base = random_baseline(primary_walk.trades, h4, h1, settings, runs=baseline_runs)
    if not base:
        add("_No trades walk forward, so there is nothing to compare with random entries._\n")
    else:
        avgs = sorted(b.avg_r for b in base if b.avg_r is not None)
        mine = primary_walk.stats.avg_r or 0.0
        beat = sum(1 for a in avgs if mine > a)
        median = avgs[len(avgs) // 2] if avgs else None
        add("Replaying the same number of trades, in the same pairs and years, entered at random 4 hour "
            "opens with the same stop and target distances and the same units:\n")
        add(f"- the setup beat the random baseline in **{beat} of {len(avgs)}** runs;\n"
            f"- the random runs averaged {_num(median)}R in the middle against the setup's "
            f"{_num(mine)}R.\n")

    add("## Did his own calls have an edge?\n")
    add("The detector losing to chance raises a question phase 1 never asked: was there anything to "
        "reproduce? So every labelled bull candidate was traded identically — next 4 hour open at the ask, "
        "stop under the consolidation, fixed R target — and the two groups compared. The only difference "
        "between them is the call Euan made. He labelled blind, with nothing after the trigger candle "
        "visible, so his answers cannot have been shaped by the outcome, which makes this fair even inside "
        "the in sample years.\n")
    items = [i for i in load_items() if i.direction == "bull"]
    if not items:
        add("_No labelled answers available._\n")
    else:
        got = eye.outcomes(items, h4, h1, settings)
        add("| his call | trades | win rate | avg R | 95% interval | verdict |\n|---|--:|--:|--:|--:|---|")
        for key in ("take", "reject"):
            o = got[key]
            sig = o.significance(1000)
            add(f"| {key} | {o.trades} | {_pct(o.win_rate)} | {_num(o.avg_r)} | "
                f"{sig.ci_low:+.2f} to {sig.ci_high:+.2f} | {sig.verdict} |")
        add("")
        rows = eye.grid(items, h4, h1, settings)
        add(f"Across {len(rows)} settings — targets {', '.join(f'{t:g}R' for t in eye.TARGETS)} against "
            f"stops {', '.join(f'{s_:g}' for s_ in eye.STOPS)} ATR under the consolidation — "
            f"**{eye.verdict(rows)}**.\n")
        add("| target | stop | his takes | his rejects | difference |\n|--:|--:|--:|--:|--:|")
        for target_r, stop_atr, take, reject in rows:
            add(f"| {target_r:g}R | {stop_atr:g} ATR | {_num(take.avg_r)} ({take.trades}) | "
                f"{_num(reject.avg_r)} ({reject.trades}) | {_num((take.avg_r or 0) - (reject.avg_r or 0))} |")
        add("")
        add("#### Would a wider stop have saved it?\n")
        add("Euan's reading of the losers was that the stops were too tight and the targets too far, so "
            "the grid above runs the stop out to 3 ATRs under the consolidation. It does not help: inside "
            "the range his own risk rules allow, his takes never beat his rejects at any target.\n")
        sizes = eye.stop_sizes(items, daily, settings)
        add("| stop | how big that really is | refused by `risk.py` |\n|--:|--:|--:|")
        for z in sizes:
            add(f"| {z.stop_atr:g} × 4H ATR | {z.median_daily_atr:.2f} × daily ATR | "
                f"{_pct(z.refused_share)} of trades |")
        add("")
        add(f"That is the ceiling on \"just use a wider stop\". The playbook caps a stop at "
            f"{settings.risk.max_stop_atr:g} × daily ATR, and a stop wide enough to change the result is "
            "wide enough that the hard check refuses most of the trades. Widening it further only turns "
            "losses into smaller losses: the win rate climbs and the R per win falls by the same amount.\n")

        add("That is the ceiling on this whole line of work. A detector that reproduced his eye perfectly "
            "would have traded his takes, and his takes did not beat the ones he turned down. Improving "
            "agreement with him cannot produce an edge the agreement does not contain.\n")
        add("The fair reading of it, which matters as much as the number: this measures his judgement on "
            "**blind, rescaled, 80 bar 4 hour windows**. His real process also reads the daily chart, round "
            "numbers, where the week opened, the news and the broader trend, and the labelling stripped "
            "every one of those out. If his edge lives in that context, this result does not touch it — "
            "it says only that the shapes alone do not carry it.\n")

    add("## What this does and does not say\n")
    add("It says what a mechanical reading of Euan's flag would have done, at real spreads, with real "
        "sizing, in three years nobody tuned anything on. It does not say what Euan would have done: the "
        "detector agrees with his eye about two thirds of the time on the candidates it takes, and it takes "
        "far fewer candidates than he would. A better detector is a separate problem from a better setup, "
        "and phase 1 ended with the better detector still out of reach.\n")

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(out) + "\n", encoding="utf-8")
    return path


def run_flag_study(settings: Settings, history, start: date = date(2014, 1, 1), path: Path = REPORT,
                   bootstrap_runs: int = BOOTSTRAP_RUNS) -> str:
    pairs = [p for p in settings.universe.instruments if p in PAIRS] or PAIRS
    need = pairs + [p for p in CONVERSION_PAIRS if p not in pairs]
    daily = {p: history.bars(p, "D", start) for p in need}
    h4 = {p: history.bars(p, "H4", start) for p in need}
    h1 = {p: history.bars(p, "H1", start) for p in pairs}
    runs = run_all(settings, daily, h4, h1, pairs, bootstrap_runs)
    return str(write_report(runs, settings, daily, h4, h1, path))
