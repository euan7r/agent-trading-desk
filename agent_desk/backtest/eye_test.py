"""Did Euan's own take and reject calls have an edge? The ceiling on any detector that copies him.

Phase 1 measured how well a detector agrees with his eye. It never asked whether his eye was
right, because it read no outcomes at all. This does, and it is a fair test even inside the in
sample years: he labelled blind, with no pair, no dates and nothing after the trigger candle, so
his answers cannot have been shaped by what happened next.

Every labelled candidate is traded the same way, so the only difference between the two groups is
the call he made. If his takes do not beat his rejects, no detector that reproduces him can make
money, however well it reproduces him — and that is worth knowing before building a better one.
"""

from __future__ import annotations

from bisect import bisect_left
from dataclasses import dataclass
from datetime import date, datetime

from agent_desk.backtest.data import Bar
from agent_desk.backtest.engine import resolve_exit
from agent_desk.backtest.significance import Significance, assess
from agent_desk.config import Settings
from agent_desk.flags.candidates import atr_series
from agent_desk.flags.tune import Item
from agent_desk.fx import pip_size
from agent_desk.schemas import Side

FLAG_BARS = 5  # the stop hangs under the last few bars, which is the consolidation
TARGETS = (1.5, 2.0, 3.0, 4.0)
STOPS = (0.5, 1.0, 2.0, 3.0)  # Euan asked for much wider stops, so the grid goes there
PRIMARY = (3.0, 0.5)


@dataclass(frozen=True)
class Outcome:
    answer: str
    r_multiples: list[float]

    @property
    def trades(self) -> int:
        return len(self.r_multiples)

    @property
    def avg_r(self) -> float | None:
        return sum(self.r_multiples) / len(self.r_multiples) if self.r_multiples else None

    @property
    def win_rate(self) -> float | None:
        return sum(1 for r in self.r_multiples if r > 0) / len(self.r_multiples) if self.r_multiples else None

    def significance(self, runs: int = 10_000) -> Significance:
        return assess(self.r_multiples, runs)


@dataclass(frozen=True)
class Done:
    """One labelled candidate traded through: the prices, the result, and when it ended."""

    entry: float
    stop: float
    target: float
    r_multiple: float
    reason: str
    entry_time: datetime
    exit_time: datetime
    bar_index: int  # index in the pair's 4 hour bars of the entry bar


def trade_detail(item: Item, h4: list[Bar], h1: list[Bar], h4_times: list, h1_times: list,
                 settings: Settings, target_r: float, stop_atr: float) -> Done | None:
    """One candidate traded: next 4 hour open at the ask, stop under the consolidation, fixed R target."""
    k = bisect_left(h4_times, item.trigger_time)
    if k >= len(h4_times) or h4_times[k] != item.trigger_time or k + 1 >= len(h4):
        return None
    window = list(item.candles)
    atr = atr_series(window)[-1] or 0.0
    if atr <= 0:
        return None
    nxt = h4[k + 1]
    slip = settings.execution.slippage_pips * pip_size(item.pair)
    entry = nxt.ask[0] + slip
    stop = min(c.low for c in window[-FLAG_BARS:]) - stop_atr * atr
    risk = entry - stop
    if risk <= 0:
        return None
    j = bisect_left(h1_times, nxt.time)
    if j >= len(h1):
        return None
    target = entry + target_r * risk
    idx, exit_price, reason = resolve_exit(Side.LONG, stop, target, h1, j, slip)
    return Done(entry=entry, stop=stop, target=target, r_multiple=(exit_price - entry) / risk,
                reason=reason, entry_time=nxt.time, exit_time=h1[idx].time, bar_index=k + 1)


def trade_one(item: Item, h4: list[Bar], h1: list[Bar], h4_times: list, h1_times: list,
              settings: Settings, target_r: float, stop_atr: float) -> float | None:
    done = trade_detail(item, h4, h1, h4_times, h1_times, settings, target_r, stop_atr)
    return None if done is None else done.r_multiple


def outcomes(items: list[Item], h4: dict[str, list[Bar]], h1: dict[str, list[Bar]], settings: Settings,
             target_r: float = PRIMARY[0], stop_atr: float = PRIMARY[1]) -> dict[str, Outcome]:
    """His takes and his rejects, traded identically."""
    h4_times = {p: [b.time for b in bars] for p, bars in h4.items()}
    h1_times = {p: [b.time for b in bars] for p, bars in h1.items()}
    groups: dict[str, list[float]] = {"take": [], "reject": []}
    for item in items:
        if item.pair not in h4 or item.answer not in groups:
            continue
        r = trade_one(item, h4[item.pair], h1[item.pair], h4_times[item.pair], h1_times[item.pair],
                      settings, target_r, stop_atr)
        if r is not None:
            groups[item.answer].append(r)
    return {k: Outcome(k, v) for k, v in groups.items()}


def grid(items: list[Item], h4: dict[str, list[Bar]], h1: dict[str, list[Bar]],
         settings: Settings) -> list[tuple[float, float, Outcome, Outcome]]:
    """The same comparison across every target and stop width, so one lucky setting cannot decide it."""
    out = []
    for target_r in TARGETS:
        for stop_atr in STOPS:
            got = outcomes(items, h4, h1, settings, target_r, stop_atr)
            out.append((target_r, stop_atr, got["take"], got["reject"]))
    return out


def verdict(rows: list[tuple[float, float, Outcome, Outcome]]) -> str:
    """One sentence on whether his calls helped, across the whole grid."""
    diffs = [(t.avg_r or 0.0) - (r.avg_r or 0.0) for _, _, t, r in rows]
    better = sum(1 for d in diffs if d > 0)
    best = max(diffs) if diffs else 0.0
    if better > len(diffs) * 0.75 and best > 0.15:
        return "his calls beat his rejects across most of the grid"
    if better == 0:
        return "his takes did worse than his rejects at every setting tried"
    return (f"his takes beat his rejects at {better} of {len(diffs)} settings, by at most "
            f"{best:+.2f}R, which is inside the noise")


@dataclass(frozen=True)
class StopSize:
    """How big one stop width really is, measured against the playbook's own limit."""

    stop_atr: float
    median_daily_atr: float
    refused: int
    total: int

    @property
    def refused_share(self) -> float:
        return self.refused / self.total if self.total else 0.0


def stop_sizes(items: list[Item], daily: dict[str, list[Bar]], settings: Settings,
               stops: tuple[float, ...] = STOPS) -> list[StopSize]:
    """What each stop width costs in daily ATRs, and how many trades `risk.py` would refuse.

    The playbook caps a stop at `max_stop_atr` daily ATRs. A wider stop is not free: past a point
    the trade stops being allowed at all, which is the real ceiling on "just use a wider stop".
    """
    from statistics import median

    from agent_desk import features as feat

    limit = settings.risk.max_stop_atr
    mids = {p: [b.mid for b in bars] for p, bars in daily.items()}
    times = {p: [c.time for c in cs] for p, cs in mids.items()}
    out = []
    for stop_atr in stops:
        ratios = []
        for item in items:
            if item.pair not in mids:
                continue
            window = list(item.candles)
            atr4 = atr_series(window)[-1] or 0.0
            if atr4 <= 0:
                continue
            k = bisect_left(times[item.pair], item.trigger_time)
            history = mids[item.pair][max(0, k - 60):k]
            daily_atr = feat.atr(history, 14) if len(history) > 15 else None
            if not daily_atr:
                continue
            entry = window[-1].close
            stop = min(c.low for c in window[-FLAG_BARS:]) - stop_atr * atr4
            ratios.append((entry - stop) / daily_atr)
        if ratios:
            out.append(StopSize(stop_atr, median(ratios), sum(1 for r in ratios if r > limit), len(ratios)))
    return out


def period_of(items: list[Item]) -> tuple[date, date]:
    times = [i.trigger_time.date() for i in items]
    return (min(times), max(times)) if times else (date.today(), date.today())
