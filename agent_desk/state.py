"""Persist the paper broker's book to SQLite so a restart never loses it."""

from __future__ import annotations

from agent_desk.broker import PaperBroker
from agent_desk.schemas import Position
from agent_desk.storage import EventLog

STATE_KEY = "paper_broker"


def save_broker(log: EventLog, broker: PaperBroker, trading_day: str | None = None) -> None:
    previous = log.get_state(STATE_KEY) or {}
    log.set_state(
        STATE_KEY,
        {
            "account_ccy": broker.account_ccy,
            "balance": broker.balance,
            "day_start_equity": broker.day_start_equity,
            "trading_day": trading_day or previous.get("trading_day"),
            "positions": [p.model_dump(mode="json") for p in broker.positions.values()],
        },
    )


def load_broker(
    log: EventLog, account_ccy: str, starting_balance: float, slippage_pips: float = 0.0
) -> tuple[PaperBroker, str | None]:
    """Rebuild the broker from the last saved state, or start fresh. Returns (broker, last trading day)."""
    broker = PaperBroker(account_ccy, starting_balance, slippage_pips)
    saved = log.get_state(STATE_KEY)
    if saved is None:
        return broker, None
    if saved["account_ccy"] != account_ccy:
        raise ValueError(
            f"Saved book is in {saved['account_ccy']} but settings say {account_ccy}. "
            "Fix [account] currency or start a new database."
        )
    broker.balance = saved["balance"]
    broker.day_start_equity = saved["day_start_equity"]
    for raw in saved["positions"]:
        pos = Position.model_validate(raw)
        broker.positions[pos.instrument] = pos
    return broker, saved.get("trading_day")
