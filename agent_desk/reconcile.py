"""Reconcile the desk's book against the OANDA practice account. OANDA is the source of truth.

Runs at the start of every cycle, before anything is decided:

- A mirrored position OANDA has closed (stop, target, or by hand) is closed in the book at
  OANDA's price and OANDA's realised P&L. Its setup, gate path, conviction and initial risk
  stay attached, so the closed trade still gets its R multiple.
- A position that fell back to paper but did reach OANDA (a timeout after the order was
  accepted) is linked to its OANDA trade by the proposal id sent with the order.
- Anything that does not match is reported as a flag: different units or levels, a trade
  OANDA has never heard of, an OANDA trade the book does not know.

Plain code, no LLM.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from agent_desk.broker import PaperBroker
from agent_desk.fx import pip_size
from agent_desk.oanda_trading import CLIENT_TAG, OandaTrade, TradeVenue
from agent_desk.schemas import ClosedTrade


@dataclass(frozen=True)
class Flag:
    kind: str
    detail: str
    instrument: str | None = None

    def __str__(self) -> str:
        return f"{self.kind}: {self.detail}"


@dataclass
class ReconcileResult:
    closed: list[ClosedTrade] = field(default_factory=list)
    flags: list[Flag] = field(default_factory=list)
    ok: bool = True  # False when OANDA could not be read at all


def _differs(a: float | None, b: float | None, instrument: str) -> bool:
    if a is None or b is None:
        return a is not b
    return abs(a - b) > pip_size(instrument) / 10


def reconcile(broker: PaperBroker, venue: TradeVenue, account_ccy: str, closed_count: int = 50) -> ReconcileResult:
    result = ReconcileResult()
    flag = lambda kind, detail, inst=None: result.flags.append(Flag(kind, detail, inst))  # noqa: E731

    try:
        venue_ccy = venue.account_currency()
        open_trades = {t.id: t for t in venue.open_trades()}
        recently_closed = {t.id: t for t in venue.closed_trades(closed_count)}
    except Exception as exc:
        result.ok = False
        flag("reconcile_failed", f"could not read the OANDA account ({type(exc).__name__}); the book was not checked")
        return result

    if venue_ccy != account_ccy:
        flag("account_currency_mismatch",
             f"OANDA account is in {venue_ccy} but settings say {account_ccy}: P&L from OANDA would be wrong")
        result.ok = False
        return result

    # A paper fallback that did reach OANDA after all: link it by the proposal id sent with the order.
    by_client = {t.client_id: t for t in open_trades.values() if t.client_id}
    tracked = {p.oanda_trade_id for p in broker.positions.values() if p.oanda_trade_id}
    for pos in broker.positions.values():
        trade = by_client.get(pos.proposal_id) if pos.oanda_trade_id is None and pos.proposal_id else None
        if trade is not None and trade.id not in tracked and trade.instrument == pos.instrument:
            pos.oanda_trade_id = trade.id
            tracked.add(trade.id)
            flag("linked_late", f"paper position matched to OANDA trade {trade.id} placed for the same proposal",
                 pos.instrument)

    for inst, pos in list(broker.positions.items()):
        if pos.oanda_trade_id is None:
            flag("paper_only", "position exists only in the paper book; OANDA holds no trade for it", inst)
            continue
        trade: OandaTrade | None = open_trades.get(pos.oanda_trade_id)
        if trade is not None:
            _compare_open(pos, trade, flag)
            continue

        trade = recently_closed.get(pos.oanda_trade_id)
        if trade is None:
            try:
                trade = venue.get_trade(pos.oanda_trade_id)
            except Exception as exc:
                flag("trade_missing", f"OANDA trade {pos.oanda_trade_id} is neither open nor found "
                     f"({type(exc).__name__}); position left in the book", inst)
                continue
        if trade.is_open:  # open, yet absent from the open list a moment ago: do not guess
            flag("trade_state_unclear", f"OANDA trade {trade.id} reports {trade.state}; position left in the book", inst)
            continue
        if abs(trade.units) != abs(pos.units):
            flag("units_mismatch", f"book had {pos.units:+,} units, OANDA trade {trade.id} was {trade.units:+,}; "
                 "OANDA's realised P&L is used", inst)
        closed = broker.settle_external(
            inst, trade.close_price if trade.close_price is not None else pos.avg_price,
            trade.realized_pl, trade.close_reason or "closed_on_oanda", trade.close_time,
        )
        if closed is not None:
            result.closed.append(closed)
            if closed.reason == "closed_on_oanda":
                flag("closed_outside_desk", f"OANDA trade {trade.id} was closed by something other than its "
                     "stop or target", inst)

    # OANDA trades the book knows nothing about.
    tracked = {p.oanda_trade_id for p in broker.positions.values() if p.oanda_trade_id}
    for trade in open_trades.values():
        if trade.id not in tracked:
            whose = "placed by the desk" if trade.client_id else f"not placed by the desk (no {CLIENT_TAG} id)"
            flag("untracked_oanda_trade", f"OANDA has open trade {trade.id} {trade.current_units:+,} "
                 f"{trade.instrument}, {whose}, that is not in the book", trade.instrument)
    return result


def _compare_open(pos, trade: OandaTrade, flag) -> None:
    """Both sides think the trade is open. OANDA's levels win; a unit difference is only reported."""
    inst = pos.instrument
    if trade.current_units != pos.units:
        flag("units_mismatch", f"book has {pos.units:+,} units, OANDA trade {trade.id} has "
             f"{trade.current_units:+,}", inst)
    for name, theirs in (("stop_loss", trade.stop_loss), ("take_profit", trade.take_profit)):
        ours = getattr(pos, name)
        if _differs(ours, theirs, inst):
            flag("level_mismatch", f"{name} is {ours} in the book and {theirs} on OANDA trade {trade.id}; "
                 "book updated to OANDA's", inst)
            setattr(pos, name, theirs)
