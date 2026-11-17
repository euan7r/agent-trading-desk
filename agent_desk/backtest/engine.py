"""Simulates the rules bar by bar with the desk's own sizing and risk checks.

Timeline for one pair:
1. A 4 hour bar closes; `PairRules` may emit a Signal (completed bars only).
2. The trade enters at the next 4 hour bar's open: ask for longs, bid for shorts, plus the
   configured slippage. Size comes from `size_for_risk` x `conviction_scale`, as in the live
   orchestrator, and the proposal must pass `RiskEngine.evaluate`, the same hard checks.
3. From the entry bar on, every 1 hour bar is checked against the stop (bid for longs, ask for
   shorts) and the target. If both are inside one 1 hour bar the stop is assumed to have hit first.
   A signal may also carry a deadline, and is then closed at the market price at that time.

A signal can ask for a target a fixed number of R from the fill (`target_r`), which is only known
once the entry price is, and for a maximum hold in trading days (`max_hold_days`).

The gate is assumed to agree (full size): the backtest tests the technical rules alone.
"""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import datetime
from typing import Any

from agent_desk import features as feat
from agent_desk.backtest.data import Bar
from agent_desk.backtest.rules import PairRules, RuleParams, Signal, session_ok
from agent_desk.config import Settings
from agent_desk.fx import pip_size, quote_to_account_rate, split
from agent_desk.orchestrator import conviction_scale, round_units
from agent_desk.risk import RiskEngine, size_for_risk
from agent_desk.schemas import Candle, PortfolioSnapshot, Position, Quote, Setup, Side, TradeProposal

ENTRY_WAIT_BARS = 6    # a signal waits at most one trading day of 4 hour bars for a London or New York open
LONDON_WAIT_BARS = 12  # the London open comes round once a day, so a London only entry may wait two days


def london_open(when: datetime) -> bool:
    """A 4 hour bar that opens inside London hours, and not Friday after 16:00 UK."""
    return "london" in feat.active_sessions(when) and session_ok(when)


@dataclass(frozen=True)
class Trade:
    instrument: str
    setup: Setup
    side: Side
    signal_time: datetime
    entry_time: datetime
    exit_time: datetime
    entry: float
    exit: float
    stop: float
    target: float
    units: int
    pnl: float            # account currency
    initial_risk: float   # account currency
    r_multiple: float
    reason: str           # stop_loss / take_profit / time_stop / end_of_data
    conviction: float
    counter_trend: bool
    daily_atr: float
    variant: str = ""     # the pre-registered variant this trade belongs to

    @property
    def year(self) -> int:
        return self.entry_time.year


@dataclass
class Rejected:
    signal: Signal
    why: str


@dataclass
class Result:
    trades: list[Trade] = field(default_factory=list)
    signals: list[Signal] = field(default_factory=list)
    rejected: list[Rejected] = field(default_factory=list)
    equity: list[tuple[datetime, float]] = field(default_factory=list)  # after every exit
    start_equity: float = 0.0


def _quotes_at(bars_by_pair: dict[str, list[Bar]], index: dict[str, list[datetime]], when: datetime) -> dict[str, Quote]:
    """Each pair's last bar close at or before `when`, as a Quote."""
    out = {}
    for pair, bars in bars_by_pair.items():
        i = bisect_right(index[pair], when) - 1
        if i >= 0:
            b = bars[i]
            out[pair] = Quote(instrument=pair, bid=b.bid[3], ask=b.ask[3], time=b.time)
    return out


def resolve_exit(side: Side, stop: float, target: float, h1: list[Bar], start: int, slippage: float,
                 deadline: datetime | None = None) -> tuple[int, float, str]:
    """Walk 1 hour bars from `start`: (index, exit price, reason). Stop wins when both hit in one bar.

    With a `deadline`, a position still open at that time is closed at the market (bid for longs,
    ask for shorts) on the first bar at or after it.
    """
    for j in range(start, len(h1)):
        b = h1[j]
        if deadline is not None and b.time >= deadline:
            return j, (b.bid[3] if side is Side.LONG else b.ask[3]), "time_stop"
        if side is Side.LONG:
            lo, hi = b.bid[2], b.bid[1]  # a long is closed at the bid
            if lo <= stop:
                return j, stop - slippage, "stop_loss"
            if hi >= target:
                return j, target, "take_profit"
        else:
            lo, hi = b.ask[2], b.ask[1]  # a short is closed at the ask
            if hi >= stop:
                return j, stop + slippage, "stop_loss"
            if lo <= target:
                return j, target, "take_profit"
    last = h1[-1]
    return len(h1) - 1, last.bid[3] if side is Side.LONG else last.ask[3], "end_of_data"


def run_backtest(
    settings: Settings,
    daily: dict[str, list[Bar]],
    h4: dict[str, list[Bar]],
    h1: dict[str, list[Bar]],
    pairs: list[str],
    params: RuleParams | None = None,
    start: datetime | None = None,
    end: datetime | None = None,
    rules_factory: Callable[[str, list[Candle]], Any] | None = None,
) -> Result:
    """Run the rules on every pair over [start, end) and simulate the trades. Pure function of its inputs."""
    s = settings
    params = params or RuleParams(max_stop_atr=s.risk.max_stop_atr, min_rr=s.risk.min_reward_to_risk)
    engine = RiskEngine(s.risk, s.account.currency)
    ccy = s.account.currency
    result = Result(start_equity=s.account.starting_equity)
    equity = s.account.starting_equity
    h4_index = {p: [b.time for b in bars] for p, bars in h4.items()}
    h1_index = {p: [b.time for b in bars] for p, bars in h1.items()}
    make_rules = rules_factory or (lambda pair, mids: PairRules(pair, mids, params, s.features))
    rules = {p: make_rules(p, [b.mid for b in daily[p]]) for p in pairs}
    daily_times = {p: [b.time for b in daily[p]] for p in pairs}
    open_until: dict[str, datetime] = {}       # pair -> exit time of its open trade
    open_positions: dict[str, Position] = {}
    pending_exits: list[tuple[datetime, Trade]] = []

    # one merged timeline of 4 hour bars across pairs, oldest first
    events = sorted((b.time, p, i) for p, bars in h4.items() if p in pairs for i, b in enumerate(bars))
    for when, pair, i in events:
        if end is not None and when >= end:
            break
        # book exits that have happened by now, in time order
        pending_exits.sort(key=lambda x: x[0])
        while pending_exits and pending_exits[0][0] <= when:
            _, trade = pending_exits.pop(0)
            equity += trade.pnl
            result.trades.append(trade)
            result.equity.append((trade.exit_time, equity))
            open_positions.pop(trade.instrument, None)
            open_until.pop(trade.instrument, None)

        bar = h4[pair][i]
        signal = rules[pair].feed(bar.mid)
        if signal is None or (start is not None and when < start):
            continue
        result.signals.append(signal)
        if pair in open_until:
            result.rejected.append(Rejected(signal, "position already open"))
            continue
        # enter at the next 4 hour open that falls in London or New York hours (never Asia only, never
        # Friday after 16:00 UK); a trigger that closes overnight waits, at most `ENTRY_WAIT_BARS` bars
        ok = london_open if signal.entry_session == "london" else session_ok
        wait = ENTRY_WAIT_BARS if signal.entry_session == "trading" else LONDON_WAIT_BARS
        nxt = next((h4[pair][k] for k in range(i + 1, min(i + 1 + wait, len(h4[pair])))
                    if ok(h4[pair][k].time)), None)
        if nxt is None:
            result.rejected.append(Rejected(signal, f"no {signal.entry_session} open to enter in"))
            continue
        slip = s.execution.slippage_pips * pip_size(pair)
        entry = nxt.ask[0] + slip if signal.side is Side.LONG else nxt.bid[0] - slip
        if signal.target_r is not None:  # a fixed R target can only be placed once the fill is known
            signal = replace(signal, target=entry + signal.side.sign * signal.target_r * abs(entry - signal.stop))
        if (signal.side is Side.LONG and not (signal.stop < entry < signal.target)) or (
                signal.side is Side.SHORT and not (signal.target < entry < signal.stop)):
            result.rejected.append(Rejected(signal, "price moved through a level before the entry"))
            continue

        quotes = _quotes_at(h4, h4_index, nxt.time)
        try:
            conv = quote_to_account_rate(pair, quotes, ccy)
        except KeyError as exc:
            result.rejected.append(Rejected(signal, str(exc)))
            continue
        scale = conviction_scale(signal.conviction, s.risk.min_conviction, s.structure.min_conviction_scale)
        base_units = size_for_risk(equity, s.risk.max_risk_per_trade_pct, abs(entry - signal.stop), conv, s.structure.lot_step)
        units = round_units(base_units * scale, s.structure.lot_step)
        if units <= 0:
            result.rejected.append(Rejected(signal, "size rounds to zero"))
            continue
        proposal = TradeProposal(
            idea_id="backtest", instrument=pair, side=signal.side, units=units, entry_price=entry,
            stop_loss=signal.stop, take_profit=signal.target, conviction=signal.conviction, setup=signal.setup,
        )
        snap = PortfolioSnapshot(balance=equity, unrealised_pnl=0.0, equity=equity, day_start_equity=equity,
                                 positions=list(open_positions.values()))
        quotes[pair] = Quote(instrument=pair, bid=nxt.bid[0], ask=nxt.ask[0], time=nxt.time)  # the live quote at entry
        verdict = engine.evaluate(proposal, snap, quotes, daily_atr=signal.daily_atr)
        if not verdict.approved:
            result.rejected.append(Rejected(signal, verdict.summary()))
            continue

        j = bisect_left(h1_index[pair], nxt.time)
        if j >= len(h1[pair]):
            result.rejected.append(Rejected(signal, "no 1 hour bars after entry"))
            continue
        deadline = None
        if signal.max_hold_days is not None:
            d = bisect_right(daily_times[pair], nxt.time) - 1 + signal.max_hold_days
            deadline = daily_times[pair][d] if d < len(daily_times[pair]) else None
        k, exit_px, reason = resolve_exit(signal.side, signal.stop, signal.target, h1[pair], j, slip, deadline)
        exit_time = h1[pair][k].time
        pnl = (exit_px - entry) * units * signal.side.sign * conv
        risk = abs(entry - signal.stop) * units * conv
        trade = Trade(pair, signal.setup, signal.side, signal.time, nxt.time, exit_time, entry, exit_px, signal.stop,
                      signal.target, units, pnl, risk, pnl / risk if risk else 0.0, reason, signal.conviction,
                      signal.counter_trend, signal.daily_atr, signal.variant)
        open_until[pair] = exit_time
        open_positions[pair] = Position(instrument=pair, units=signal.side.sign * units, avg_price=entry,
                                        stop_loss=signal.stop, take_profit=signal.target, opened_at=nxt.time)
        pending_exits.append((exit_time, trade))

    for _, trade in sorted(pending_exits, key=lambda x: x[0]):
        equity += trade.pnl
        result.trades.append(trade)
        result.equity.append((trade.exit_time, equity))
    return result
