"""Order placement and trade lookups on the OANDA **practice** account.

The desk's own book (the PaperBroker) stays the record of what each trade was
for. This module mirrors every order to OANDA practice so fills, stops and
targets come from a real venue, and lets reconciliation read back what OANDA
did. Plain code: no LLM ever reaches this module.

Anything except `practice` is refused, here as well as in `OandaFeed`.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Protocol

from pydantic import BaseModel

from agent_desk.fx import pip_size
from agent_desk.market import HOSTS, OandaError, OandaFeed, parse_time

CLIENT_TAG = "agent-trading-desk"


class OrderRejected(OandaError):
    """OANDA answered and did not fill the order (margin, market halted, bad stop...)."""


class OandaTrade(BaseModel):
    id: str
    instrument: str
    state: str                          # OPEN, CLOSED or CLOSE_WHEN_TRADEABLE
    units: int                          # signed, as opened
    current_units: int                  # signed, what is still open
    price: float                        # average open price
    open_time: datetime
    stop_loss: float | None = None
    take_profit: float | None = None
    client_id: str | None = None        # the desk's proposal id, sent with the order
    realized_pl: float = 0.0            # account currency
    close_price: float | None = None
    close_time: datetime | None = None
    close_reason: str | None = None     # stop_loss, take_profit or closed_on_oanda

    @property
    def is_open(self) -> bool:
        return self.state != "CLOSED"


class TradeVenue(Protocol):
    """What the orchestrator and reconciliation need from OANDA. Tests use a fake."""

    def account_currency(self) -> str: ...

    def place_market_order(
        self, instrument: str, units: int, stop_loss: float | None, take_profit: float | None, client_id: str | None
    ) -> OandaTrade: ...

    def open_trades(self) -> list[OandaTrade]: ...

    def closed_trades(self, count: int = 50) -> list[OandaTrade]: ...

    def get_trade(self, trade_id: str) -> OandaTrade: ...


# ---------------------------------------------------------------- pure helpers


def price_str(instrument: str, price: float) -> str:
    """OANDA rejects prices with too many decimals: 3 for JPY pairs, 5 for the rest."""
    return f"{price:.{3 if pip_size(instrument) == 0.01 else 5}f}"


def order_body(
    instrument: str, units: int, stop_loss: float | None, take_profit: float | None, client_id: str | None
) -> dict[str, Any]:
    """The JSON for a market order. `units` is signed: positive buys, negative sells."""
    if units == 0:
        raise ValueError("units must not be zero")
    order: dict[str, Any] = {
        "type": "MARKET",
        "instrument": instrument,
        "units": str(units),
        "timeInForce": "FOK",
        "positionFill": "DEFAULT",
    }
    if stop_loss is not None:
        order["stopLossOnFill"] = {"price": price_str(instrument, stop_loss), "timeInForce": "GTC"}
    if take_profit is not None:
        order["takeProfitOnFill"] = {"price": price_str(instrument, take_profit), "timeInForce": "GTC"}
    if client_id:
        ext = {"id": client_id, "tag": CLIENT_TAG}
        order["clientExtensions"] = ext
        order["tradeClientExtensions"] = ext
    return {"order": order}


def _close_reason(raw: dict[str, Any]) -> str | None:
    if raw.get("state") != "CLOSED":
        return None
    if (raw.get("stopLossOrder") or {}).get("state") == "FILLED":
        return "stop_loss"
    if (raw.get("takeProfitOrder") or {}).get("state") == "FILLED":
        return "take_profit"
    if (raw.get("trailingStopLossOrder") or {}).get("state") == "FILLED":
        return "stop_loss"
    return "closed_on_oanda"  # closed by hand, a margin closeout, or anything else the desk did not do


def parse_trade(raw: dict[str, Any]) -> OandaTrade:
    def level(key: str) -> float | None:
        order = raw.get(key) or {}
        return float(order["price"]) if order.get("price") else None

    return OandaTrade(
        id=str(raw["id"]),
        instrument=raw["instrument"],
        state=raw.get("state", "OPEN"),
        units=int(float(raw.get("initialUnits", raw.get("currentUnits", 0)))),
        current_units=int(float(raw.get("currentUnits", 0))),
        price=float(raw["price"]),
        open_time=parse_time(raw["openTime"]),
        stop_loss=level("stopLossOrder"),
        take_profit=level("takeProfitOrder"),
        client_id=(raw.get("clientExtensions") or {}).get("id"),
        realized_pl=float(raw.get("realizedPL", 0.0)),
        close_price=float(raw["averageClosePrice"]) if raw.get("averageClosePrice") else None,
        close_time=parse_time(raw["closeTime"]) if raw.get("closeTime") else None,
        close_reason=_close_reason(raw),
    )


def parse_order_response(
    data: dict[str, Any], instrument: str, stop_loss: float | None, take_profit: float | None, client_id: str | None
) -> OandaTrade:
    """Turn the reply to a market order into the trade it opened, or raise OrderRejected."""
    for key in ("orderRejectTransaction", "orderCancelTransaction"):
        if key in data:
            txn = data[key]
            raise OrderRejected(txn.get("rejectReason") or txn.get("reason") or "order not filled")
    fill = data.get("orderFillTransaction")
    opened = (fill or {}).get("tradeOpened")
    if not opened:
        raise OrderRejected("order filled without opening a trade (it may have reduced an existing position)")
    return OandaTrade(
        id=str(opened["tradeID"]),
        instrument=instrument,
        state="OPEN",
        units=int(float(opened["units"])),
        current_units=int(float(opened["units"])),
        price=float(opened.get("price") or fill["price"]),
        open_time=parse_time(fill["time"]),
        stop_loss=stop_loss,
        take_profit=take_profit,
        client_id=client_id,
    )


# ---------------------------------------------------------------- the client


class OandaTradeReader(OandaFeed):
    """Read only view of the practice account's trades. It has no method that sends an order.

    The dashboard uses this class, so nothing it does can place, change or close a trade.
    """

    def __init__(self, token: str, account_id: str, env: str = "practice", session=None):
        if env != "practice":
            raise ValueError(f"The desk only talks to the OANDA practice account, not '{env}'.")
        super().__init__(token, account_id, env, session)
        if self.base != HOSTS["practice"]:  # belt and braces: never talk to another host
            raise ValueError("The desk only talks to the OANDA practice host.")

    def account_currency(self) -> str:
        return self.get_account_summary()["currency"]

    def open_trades(self) -> list[OandaTrade]:
        data = self._get(f"/v3/accounts/{self.account_id}/openTrades")
        return [parse_trade(t) for t in data.get("trades", [])]

    def closed_trades(self, count: int = 50) -> list[OandaTrade]:
        data = self._get(f"/v3/accounts/{self.account_id}/trades", {"state": "CLOSED", "count": count})
        return [parse_trade(t) for t in data.get("trades", [])]

    def get_trade(self, trade_id: str) -> OandaTrade:
        return parse_trade(self._get(f"/v3/accounts/{self.account_id}/trades/{trade_id}")["trade"])


class OandaTrader(OandaTradeReader):
    """Places market orders and reads trades on the practice account. Refuses anything else."""

    def _post(self, path: str, body: dict[str, Any]) -> dict[str, Any]:
        resp = self.session.post(f"{self.base}{path}", json=body, timeout=15)
        data: dict[str, Any] = {}
        try:
            data = resp.json()
        except ValueError:
            pass
        # 400 and 404 on an order carry a reject transaction: OANDA answered, the order was refused.
        if resp.status_code in (400, 404) and "orderRejectTransaction" in data:
            return data
        if resp.status_code >= 400:
            raise OandaError(f"OANDA {resp.status_code} on {path}: {resp.text[:200]}")
        return data

    def place_market_order(
        self, instrument: str, units: int, stop_loss: float | None, take_profit: float | None, client_id: str | None
    ) -> OandaTrade:
        data = self._post(
            f"/v3/accounts/{self.account_id}/orders", order_body(instrument, units, stop_loss, take_profit, client_id)
        )
        return parse_order_response(data, instrument, stop_loss, take_profit, client_id)
