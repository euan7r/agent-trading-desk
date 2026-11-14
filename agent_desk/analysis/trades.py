"""Open and closed trades, and the full reasoning chain behind any one of them.

A trade is traced by its proposal id: the `pair_outcome` event of the cycle that
opened it holds the macro view, technical view, gate decision, critique, proposal,
risk review and fill; the `risk_verdict` event holds every hard check; the
`cycle_report` holds the news brief every agent in that cycle worked from.
"""

from __future__ import annotations

from typing import Any

from agent_desk.oanda_trading import OandaTrade
from agent_desk.state import STATE_KEY
from agent_desk.storage import EventLog


def _side(units: float) -> str:
    return "long" if units > 0 else "short"


def book_positions(log: EventLog) -> tuple[list[dict[str, Any]], str]:
    """The desk's open positions and where they were read from.

    Live runs save the book to the `state` table. Dry runs never save it (each one starts from a clean
    book), so for a dry run database the book at the end of the latest cycle is used instead.
    """
    saved = log.get_state(STATE_KEY)
    if saved is not None:
        return list(saved.get("positions", [])), "book"
    reports = log.events(type="cycle_report", limit=1)
    if reports:
        end = reports[0]["payload"].get("equity_end") or {}
        return list(end.get("positions", [])), "latest cycle"
    return [], "none"


def open_trades(log: EventLog, oanda: list[OandaTrade] | None = None) -> list[dict[str, Any]]:
    """Open trades for display. With `oanda` (the practice account's open trades) OANDA's levels win,
    and OANDA trades the book does not know are listed too, marked untracked."""
    positions, source = book_positions(log)
    by_trade_id = {t.id: t for t in oanda or []}
    out, seen = [], set()
    for p in positions:
        trade = by_trade_id.get(p.get("oanda_trade_id") or "")
        row = {
            "instrument": p["instrument"],
            "side": _side(p["units"]),
            "units": abs(p["units"]),
            "entry": p["avg_price"],
            "stop": p.get("stop_loss"),
            "target": p.get("take_profit"),
            "setup": p.get("setup") or "none",
            "gate_path": p.get("gate_path"),
            "conviction": p.get("conviction"),
            "initial_risk": p.get("initial_risk"),
            "opened_at": p.get("opened_at"),
            "proposal_id": p.get("proposal_id"),
            "oanda_trade_id": p.get("oanda_trade_id"),
            "source": source if trade is None else "OANDA",
        }
        if trade is not None:
            seen.add(trade.id)
            row.update(entry=trade.price, stop=trade.stop_loss, target=trade.take_profit, units=abs(trade.current_units))
        out.append(row)
    for trade in oanda or []:
        if trade.id not in seen:
            out.append({
                "instrument": trade.instrument, "side": _side(trade.current_units), "units": abs(trade.current_units),
                "entry": trade.price, "stop": trade.stop_loss, "target": trade.take_profit, "setup": "none",
                "gate_path": None, "conviction": None, "initial_risk": None, "opened_at": trade.open_time.isoformat(),
                "proposal_id": trade.client_id, "oanda_trade_id": trade.id, "source": "OANDA (not in the book)",
            })
    return out


def closed_trades(log: EventLog) -> list[dict[str, Any]]:
    """Closed trades, newest first."""
    return sorted(log.closed_trades(), key=lambda r: r["closed_at"], reverse=True)


def trade_chain(log: EventLog, proposal_id: str | None) -> dict[str, Any] | None:
    """Everything the desk thought and decided on the way to one trade. None if the trail is not in the log."""
    if not proposal_id:
        return None
    outcome = next(
        (e for e in log.events(type="pair_outcome", contains=proposal_id, limit=5)
         if (e["payload"].get("proposal") or {}).get("id") == proposal_id), None,
    )
    if outcome is None:
        return None
    run_id, p = outcome["run_id"], outcome["payload"]

    brief = None
    reports = log.events(type="cycle_report", run_id=run_id, limit=1)
    if reports:
        brief = reports[0]["payload"].get("brief")
    if brief is None:  # the cycle died before its report: fall back to the analyst's own output
        for e in log.events(type="agent_output", run_id=run_id, limit=50):
            if e["payload"].get("output_type") == "DataBrief":
                brief = e["payload"]["output"]
                break

    verdict = next(
        (e["payload"] for e in log.events(type="risk_verdict", run_id=run_id, limit=50)
         if e["payload"].get("proposal_id") == proposal_id), None,
    )
    first = next(  # the proposal as first sized, before the Risk Officer could cut it
        (e["payload"] for e in log.events(type="trade_proposal", run_id=run_id, limit=50, newest_first=False)
         if e["payload"].get("id") == proposal_id), None,
    )
    proposal = p.get("proposal") or {}
    closed = [t for t in log.closed_trades() if t.get("proposal_id") == proposal_id]
    return {
        "run_id": run_id,
        "time": outcome["ts"],
        "instrument": p["instrument"],
        "status": p.get("status"),
        "detail": p.get("detail"),
        "brief": brief,
        "macro": p.get("macro"),
        "technical": p.get("technical"),
        "setup": p.get("setup") or proposal.get("setup"),
        "gate": p.get("gate"),
        "critique": p.get("critique"),
        "conviction": p.get("conviction"),
        "levels_source": p.get("levels_source"),
        "proposal": proposal,
        "engine_checks": (verdict or {}).get("checks", []),
        "engine_approved": (verdict or {}).get("approved"),
        "review": p.get("review"),
        "fill": p.get("fill"),
        "size": {
            "gate_multiplier": (p.get("gate") or {}).get("size_multiplier"),
            "advocate_reduced": bool(proposal.get("advocate_reduced")),
            "officer_reduced": bool(proposal.get("officer_reduced")),
            "units_proposed": (first or proposal).get("units"),
            "units_final": proposal.get("units"),
        },
        "closed": closed,
    }
