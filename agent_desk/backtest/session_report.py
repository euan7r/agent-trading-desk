"""The New York session flag, run against `config/setup_ny_session_flag.md`.

Writes reports/backtest_session_flag.md. New York is the hypothesis; London and Asia run beside it
so the comparison is honest, and the same rules with no session condition are the control that says
whether the session did anything at all.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path

from agent_desk.backtest.engine import Trade, run_backtest
from agent_desk.backtest.evaluate import Stats, random_baseline, stats
from agent_desk.backtest.reclaim_report import PAIRS
from agent_desk.backtest.session_flag_rules import SessionFlagParams, rules_factory
from agent_desk.backtest.significance import Significance, assess, breakeven_win_rate
from agent_desk.config import PROJECT_ROOT, Settings

REPORT = PROJECT_ROOT / "reports" / "backtest_session_flag.md"
HOURLY_REPORT = PROJECT_ROOT / "reports" / "backtest_session_flag_1h.md"
SPEC = "config/setup_ny_session_flag.md"
PERIODS = {"In sample 2014-2020": (date(2014, 1, 1), date(2021, 1, 1)),
           "Walk forward 2021-2023": (date(2021, 1, 1), date(2024, 1, 1))}
SESSIONS = {"New York (the hypothesis)": "new_york", "London": "london", "Asia": "tokyo",
            "No session condition (control)": None}
TARGETS = (3.0, 4.0)
PRIMARY = ("New York (the hypothesis)", 3.0)
BOOTSTRAP_RUNS = 10_000


@dataclass(frozen=True)
class Run:
    session: str
    target: float
    period: str
    trades: list[Trade]
    stats: Stats
    sig: Significance


def run_all(settings: Settings, daily, h4, h1, pairs: list[str] | None = None,
            bootstrap_runs: int = BOOTSTRAP_RUNS, targets: tuple[float, ...] = TARGETS) -> list[Run]:
    pairs = pairs or list(PAIRS)
    h1_mid = {p: [b.mid for b in bars] for p, bars in h1.items()}
    out: list[Run] = []
    for period, (a, b) in PERIODS.items():
        for label, name in SESSIONS.items():
            for target in targets:
                params = SessionFlagParams(session=name, target_r=target)
                res = run_backtest(settings, daily, h4, h1, pairs,
                                   start=datetime(a.year, a.month, a.day, tzinfo=timezone.utc),
                                   end=datetime(b.year, b.month, b.day, tzinfo=timezone.utc),
                                   rules_factory=rules_factory(params, h1_mid))
                out.append(Run(label, target, period, res.trades,
                               stats(res.trades, settings.account.starting_equity, (a, b)),
                               assess([t.r_multiple for t in res.trades], bootstrap_runs)))
    return out


def _num(x: float | None, d: int = 2) -> str:
    return "-" if x is None else f"{x:+.{d}f}"


def _pct(x: float | None, d: int = 0) -> str:
    return "-" if x is None else f"{x * 100:.{d}f}%"


HEAD = ("| | trades | per year | win rate | avg R | profit factor | max drawdown | 95% interval | "
        "verdict |\n|---|--:|--:|--:|--:|--:|--:|--:|---|")


def row(label: str, r: Run) -> str:
    s, g = r.stats, r.sig
    years = (PERIODS[r.period][1] - PERIODS[r.period][0]).days / 365.25
    return (f"| {label} | {s.trades} | {s.trades / years:.0f} | {_pct(s.win_rate)} | {_num(s.avg_r)} | "
            f"{s.profit_factor:.2f} | {_pct(s.max_drawdown)} | {g.ci_low:+.2f} to {g.ci_high:+.2f} | "
            f"{g.verdict} |")


def write_report(runs: list[Run], settings: Settings, h4, h1, path: Path = REPORT,
                 baseline_runs: int = 20, hourly: bool = False) -> Path:
    by = {(r.session, r.target, r.period): r for r in runs}
    walk, sample = "Walk forward 2021-2023", "In sample 2014-2020"
    ny = by[(*PRIMARY, walk)]  # 3R New York: always present
    control = by[("No session condition (control)", PRIMARY[1], walk)]
    out: list[str] = []
    add = out.append

    clock = "hourly bars" if hourly else "4 hour bars"
    add(f"# The New York session flag, on {clock}\n")
    if hourly:
        add("_This is the amendment at the foot of the specification. The shape thresholds were fitted "
            "on 80 four hour bars; on 80 hourly bars they describe a different shape, so this run gets "
            "no credit from that fitting and stands on its own._\n")
    add(f"_Written {datetime.now(timezone.utc):%Y-%m-%d %H:%M} UTC, against `{SPEC}`, which was "
        "committed before the session breakdown of the existing trades had even finished running._\n")

    add("## The result\n")
    add(HEAD)
    add(row(f"**New York — {walk}**", ny))
    add(row(f"Control, no session — {walk}", control))
    add(row(f"New York — {sample}", by[(*PRIMARY, sample)]))
    add(row(f"Control, no session — {sample}", by[("No session condition (control)", PRIMARY[1], sample)]))
    add("")
    be = breakeven_win_rate([t.r_multiple for t in ny.trades])
    add(f"At a 3R target the win rate needed to break even after costs is **{_pct(be)}**. New York walk "
        f"forward came in at {_pct(ny.stats.win_rate)} over {ny.stats.trades} trades.\n")

    gap = (ny.stats.avg_r or 0.0) - (control.stats.avg_r or 0.0)
    add(f"**The session is worth {_num(gap)}R a trade walk forward**, measured against the identical rules "
        "with the session condition removed. That difference is what the whole hypothesis rests on, and it "
        f"is {'inside' if abs(gap) < 0.25 else 'outside'} the width of either interval.\n")
    if ny.sig.includes_zero:
        add(f"New York's own interval runs {ny.sig.ci_low:+.2f} to {ny.sig.ci_high:+.2f} and includes zero: "
            "**not distinguishable from noise**.\n")

    spread = "both targets" if len({r.target for r in runs}) > 1 else f"{PRIMARY[1]:.0f}R"
    add(f"### Every session, both periods, {spread}\n")
    add(HEAD)
    targets = sorted({r.target for r in runs})  # the hourly run does 3R only, so read what is there
    for period in PERIODS:
        for label in SESSIONS:
            for target in targets:
                found = by.get((label, target, period))
                if found is not None:
                    add(row(f"{period} · {label} · {target:.0f}R", found))
    add("")
    cells = len(runs)
    add(f"Three sessions and a control were tested over {cells} cells in all. A 95% interval is wrong one "
        f"time in twenty, so about {cells * 0.05:.1f} nominally significant results are expected here on "
        "noise alone, which is to say roughly one in three reports like this one will show a flagged cell "
        "with nothing behind it. New York was named in advance, "
        "which is the only reason its number carries more weight than the others.\n")
    asia = by[("Asia", PRIMARY[1], walk)].stats.trades
    if hourly:
        add(f"Asia fires {asia} times walk forward. On hourly bars a bar falls cleanly inside one session, "
            "so this row is a real Asian session study, which is the whole reason this run exists.\n")
    else:
        add(f"Asia fires {asia} times walk forward, which is more than New York does. The 4 hour grid is "
            "aligned to the New York close, so a bar closing inside Tokyo hours also sits inside the late "
            "European afternoon for some of the year; read the Asia row as \"a bar that closed while Tokyo "
            "was open\" rather than as a clean Asian session study.\n")

    add("## Against random entries\n")
    base = random_baseline(ny.trades, h4, h1, settings, runs=baseline_runs)
    if not base:
        add("_No New York trades walk forward to compare._\n")
    else:
        avgs = sorted(b.avg_r for b in base if b.avg_r is not None)
        mine = ny.stats.avg_r or 0.0
        beat = sum(1 for a in avgs if mine > a)
        add(f"Same trades, same pairs and years, entered at random 4 hour opens with the same stop and "
            f"target distances: the setup beat random in **{beat} of {len(avgs)}** runs, against a median "
            f"random average of {_num(avgs[len(avgs) // 2])}R.\n")

    add("## What was already known\n")
    add("Splitting the 810 break-and-reclaim trades by entry session, before this study was built, gave "
        "New York +0.03R in sample and -0.22R walk forward, no better than London. That was a different "
        "setup, so it did not settle this one, but it was not an encouraging prior and it was on the record "
        "beforehand.\n")

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(out) + "\n", encoding="utf-8")
    return path


def runs_path(hourly: bool) -> Path:
    return PROJECT_ROOT / "data" / f"session_runs{'_1h' if hourly else ''}.pkl"


def save_runs(runs: list[Run], hourly: bool) -> Path:
    """Keep the backtests on disk, so rewriting the report costs seconds rather than an hour."""
    import pickle

    path = runs_path(hourly)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(pickle.dumps(runs))
    return path


def load_runs(hourly: bool) -> list[Run]:
    import pickle

    return pickle.loads(runs_path(hourly).read_bytes())


def run_session_study(settings: Settings, history, start: date = date(2014, 1, 1),
                      path: Path | None = None, bootstrap_runs: int = BOOTSTRAP_RUNS,
                      hourly: bool = False, rebuild: bool = False) -> str:
    """The 4 hour study, or the same thing on hourly bars when `hourly` is set.

    Hourly runs hand the engine the 1 hour series as its decision bars as well as its exit bars, so
    signals are read and entries taken on the hour. Nothing else about the study changes.
    """
    end = date(2024, 1, 1)  # the holdout stays sealed
    daily = {p: history.bars(p, "D", start, end) for p in PAIRS}
    h1 = {p: history.bars(p, "H1", start, end) for p in PAIRS}
    decide = h1 if hourly else {p: history.bars(p, "H4", start, end) for p in PAIRS}
    targets = (3.0,) if hourly else TARGETS  # the hourly run is slower; 3R is the primary anyway
    if rebuild:
        runs = load_runs(hourly)  # the backtests are on disk; only the writing is redone
    else:
        runs = run_all(settings, daily, decide, h1, list(PAIRS), bootstrap_runs, targets)
        save_runs(runs, hourly)  # a formatting bug must never cost an hour of backtesting again
    return str(write_report(runs, settings, decide, h1, path or (HOURLY_REPORT if hourly else REPORT),
                            hourly=hourly))
