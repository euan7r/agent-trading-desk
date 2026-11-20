"""Break and reclaim, run against `config/setup_break_and_reclaim.md`. Writes reports/backtest_reclaim.md.

The spec was committed before any data for this setup was looked at. This runs it, reports every
pre-registered alternative, and splits the same trades by the three features the spec records but
does not require: the daily context, the 1 hour flag, and how quickly the reclaim came.

Nothing here chooses anything. If the primary result is bad, it is bad.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path

from agent_desk.backtest.engine import Trade, run_backtest
from agent_desk.backtest.evaluate import Stats, random_baseline, stats
from agent_desk.backtest.reclaim_rules import ReclaimParams, rules_factory
from agent_desk.backtest.significance import Significance, assess, breakeven_win_rate
from agent_desk.config import PROJECT_ROOT, Settings

REPORT = PROJECT_ROOT / "reports" / "backtest_reclaim.md"
SPEC = "config/setup_break_and_reclaim.md"
PERIODS = {"In sample 2014-2020": (date(2014, 1, 1), date(2021, 1, 1)),
           "Walk forward 2021-2023": (date(2021, 1, 1), date(2024, 1, 1))}
PAIRS = ("AUD_CAD AUD_CHF AUD_JPY AUD_NZD AUD_USD CAD_CHF CAD_JPY CHF_JPY EUR_AUD EUR_CAD EUR_CHF "
         "EUR_GBP EUR_JPY EUR_NZD EUR_USD GBP_AUD GBP_CAD GBP_CHF GBP_JPY GBP_NZD GBP_USD NZD_CAD "
         "NZD_CHF NZD_JPY NZD_USD USD_CAD USD_CHF USD_JPY").split()
VARIANTS = {
    "primary (3R, swing highs)": ReclaimParams(target_r=3.0, min_rejections=1),
    "4R": ReclaimParams(target_r=4.0, min_rejections=1),
    "two rejections": ReclaimParams(target_r=3.0, min_rejections=2),
    "1H flag required": ReclaimParams(target_r=3.0, min_rejections=1, require_flag=True),
}
PRIMARY = "primary (3R, swing highs)"
BOOTSTRAP_RUNS = 10_000


@dataclass(frozen=True)
class Run:
    variant: str
    period: str
    trades: list[Trade]
    stats: Stats
    sig: Significance


def feature(trade: Trade, key: str) -> str:
    for part in (trade.variant or "").split(";"):
        if part.startswith(key + "="):
            return part.split("=", 1)[1]
    return "?"


def run_all(settings: Settings, daily, h4, h1, pairs: list[str] | None = None,
            bootstrap_runs: int = BOOTSTRAP_RUNS) -> list[Run]:
    pairs = pairs or PAIRS
    h1_mid = {p: [b.mid for b in bars] for p, bars in h1.items()}
    out: list[Run] = []
    for period, (a, b) in PERIODS.items():
        for name, params in VARIANTS.items():
            res = run_backtest(settings, daily, h4, h1, pairs,
                               start=datetime(a.year, a.month, a.day, tzinfo=timezone.utc),
                               end=datetime(b.year, b.month, b.day, tzinfo=timezone.utc),
                               rules_factory=rules_factory(params, h1_mid))
            out.append(Run(name, period, res.trades,
                           stats(res.trades, settings.account.starting_equity, (a, b)),
                           assess([t.r_multiple for t in res.trades], bootstrap_runs)))
    return out


def _num(x: float | None, d: int = 2) -> str:
    return "-" if x is None else f"{x:+.{d}f}"


def _pct(x: float | None, d: int = 0) -> str:
    return "-" if x is None else f"{x * 100:.{d}f}%"


HEAD = ("| | trades | per year | win rate | avg R | profit factor | Sharpe | max drawdown | "
        "95% interval | verdict |\n|---|--:|--:|--:|--:|--:|--:|--:|--:|---|")


def row(label: str, r: Run) -> str:
    s, g = r.stats, r.sig
    years = (PERIODS[r.period][1] - PERIODS[r.period][0]).days / 365.25
    return (f"| {label} | {s.trades} | {s.trades / years:.0f} | {_pct(s.win_rate)} | {_num(s.avg_r)} | "
            f"{s.profit_factor:.2f} | {_num(s.sharpe)} | {_pct(s.max_drawdown)} | "
            f"{g.ci_low:+.2f} to {g.ci_high:+.2f} | {g.verdict} |")


def split_rows(trades: list[Trade], key: str, bucket=None, runs: int = 2000) -> list[str]:
    groups: dict[str, list[float]] = {}
    for t in trades:
        name = feature(t, key)
        groups.setdefault(bucket(name) if bucket else name, []).append(t.r_multiple)
    out = []
    for name in sorted(groups):
        rs = groups[name]
        sig = assess(rs, runs)
        out.append(f"| {name} | {len(rs)} | {_num(sum(rs) / len(rs))} | "
                   f"{sig.ci_low:+.2f} to {sig.ci_high:+.2f} | {sig.verdict} |")
    return out


def write_report(runs: list[Run], settings: Settings, h4, h1, path: Path = REPORT,
                 baseline_runs: int = 20) -> Path:
    by = {(r.variant, r.period): r for r in runs}
    walk, sample = "Walk forward 2021-2023", "In sample 2014-2020"
    primary = by[(PRIMARY, walk)]
    out: list[str] = []
    add = out.append

    add("# Break and reclaim\n")
    add(f"_Written {datetime.now(timezone.utc):%Y-%m-%d %H:%M} UTC, against the specification in "
        f"`{SPEC}`, which was committed before any data for this setup was looked at._\n")

    add("## The result\n")
    add(HEAD)
    add(row(f"**{walk} — primary**", primary))
    add(row(f"{sample} — primary", by[(PRIMARY, sample)]))
    add("")
    be = breakeven_win_rate([t.r_multiple for t in primary.trades])
    add(f"The win rate needed to break even after costs at a 3R target is **{_pct(be)}**. Walk forward it "
        f"came in at {_pct(primary.stats.win_rate)} over {primary.stats.trades} trades.\n")
    if (primary.stats.avg_r or 0) <= 0:
        add("**The setup lost money in the years nobody tuned anything on.** It is not a close call that "
            "better exits would rescue: the average trade is negative before any of the alternatives are "
            "considered.\n")
    elif primary.sig.includes_zero:
        add("It made money walk forward, and the interval includes zero, so it is not distinguishable from "
            "noise on this sample.\n")
    else:
        add("It made money walk forward and the interval is clear of zero. One period is not a licence to "
            "size up, but this is the first result in the whole project that clears its own bar.\n")

    add("### Frequency\n")
    add(f"Across 28 pairs the sequence fired **{by[(PRIMARY, walk)].stats.trades} times in three years** "
        f"walk forward and {by[(PRIMARY, sample)].stats.trades} times in seven years in sample — a trade "
        "every week or two, which is what Euan said to expect and is enough to measure properly. The three "
        "pair studies before this one never had that.\n")

    add("### Every pre-registered alternative\n")
    add(HEAD)
    for period in PERIODS:
        for name in VARIANTS:
            add(row(f"{period} · {name}", by[(name, period)]))
    add("")
    add("These are reported because they were fixed in advance, not so that the best one can be adopted. "
        "The trailing stop alternative in the spec is **not yet implemented**: the engine exits on a fixed "
        "stop and target, and adding a trail is a change to shared code that this study has not made. It is "
        "outstanding, not quietly dropped.\n")

    add("## The three recorded features\n")
    add("The spec records these and does not require them, and every trade is the same size whatever they "
        "say, so the comparison is readable.\n")
    for key, title, bucket in (
        ("flag", "A 1 hour flag before entry", None),
        ("ctx", "The daily context at the break", None),
        ("reclaim", "How quickly the reclaim came", lambda v: "1 to 3 bars" if v.isdigit() and int(v) <= 3
         else "4 to 10 bars"),
    ):
        add(f"### {title}\n")
        for period in PERIODS:
            add(f"**{period}**\n")
            add("| | trades | avg R | 95% interval | verdict |\n|---|--:|--:|--:|---|")
            out.extend(split_rows(by[(PRIMARY, period)].trades, key, bucket))
            add("")

    add("## Against random entries\n")
    base = random_baseline(primary.trades, h4, h1, settings, runs=baseline_runs)
    if not base:
        add("_No trades walk forward to compare._\n")
    else:
        avgs = sorted(b.avg_r for b in base if b.avg_r is not None)
        mine = primary.stats.avg_r or 0.0
        beat = sum(1 for a in avgs if mine > a)
        add(f"Same trades, same pairs and years, entered at random 4 hour opens with the same stop and "
            f"target distances: the setup beat random in **{beat} of {len(avgs)}** runs, against a median "
            f"random average of {_num(avgs[len(avgs) // 2])}R.\n")

    add("## What happens to the spec now\n")
    add(f"Nothing. `{SPEC}` is the document this was run against and it does not change on the basis of "
        "this result. A different definition of any step is a new study, with a new specification, a new "
        "date and this one left in the repository beside it.\n")

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(out) + "\n", encoding="utf-8")
    return path


def run_reclaim_study(settings: Settings, history, start: date = date(2014, 1, 1), path: Path = REPORT,
                      bootstrap_runs: int = BOOTSTRAP_RUNS) -> str:
    daily = {p: history.bars(p, "D", start) for p in PAIRS}
    h4 = {p: history.bars(p, "H4", start) for p in PAIRS}
    h1 = {p: history.bars(p, "H1", start) for p in PAIRS}
    runs = run_all(settings, daily, h4, h1, list(PAIRS), bootstrap_runs)
    return str(write_report(runs, settings, h4, h1, path))
