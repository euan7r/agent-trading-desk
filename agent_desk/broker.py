"""Paper broker: simulates fills against live quotes.

Netting model like OANDA: one position per instrument. Buys fill at the ask,
sells at the bid, plus configurable slippage. Stops and take profits are
checked against each new set of quotes.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime

from agent_desk.fx import pip_size, quote_to_account_rate
from agent_desk.schemas import (
    ClosedTrade,
    Fill,
    Order,
    PortfolioSnapshot,
    Position,
    Quote,
    Side,
    utcnow,
)


def initial_risk(entry: float, stop: float | None, units: int, conv: float) -> float | None:
    """Account currency lost if the stop is hit from `entry`. None without a stop."""
    if stop is None:
        return None
    return abs(entry - stop) * abs(units) * conv


class PaperBroker:
    def __init__(self, account_ccy: str, starting_balance: float, slippage_pips: float = 0.0):
        self.account_ccy = account_ccy
        self.balance = starting_balance
        self.slippage_pips = slippage_pips
        self.positions: dict[str, Position] = {}
        self.closed_trades: list[ClosedTrade] = []
        self.day_start_equity = starting_balance

    # ------------------------------------------------------------ pricing

    def _fill_price(self, instrument: str, side: Side, quote: Quote) -> float:
        slip = self.slippage_pips * pip_size(instrument)
        return quote.ask + slip if side is Side.LONG else quote.bid - slip

    def unrealised_pnl(self, quotes: Mapping[str, Quote]) -> float:
        total = 0.0
        for pos in self.positions.values():
            q = quotes[pos.instrument]
            exit_px = q.bid if pos.units > 0 else q.ask  # what you'd get closing now
            conv = quote_to_account_rate(pos.instrument, quotes, self.account_ccy)
            total += (exit_px - pos.avg_price) * pos.units * conv
        return total

    def snapshot(self, quotes: Mapping[str, Quote]) -> PortfolioSnapshot:
        unreal = self.unrealised_pnl(quotes)
        return PortfolioSnapshot(
            balance=self.balance,
            unrealised_pnl=unreal,
            equity=self.balance + unreal,
            day_start_equity=self.day_start_equity,
            positions=list(self.positions.values()),
        )

    def roll_day(self, quotes: Mapping[str, Quote]) -> None:
        """Call at the start of each trading day to reset the daily loss baseline."""
        self.day_start_equity = self.snapshot(quotes).equity

    # ------------------------------------------------------------ execution

    def execute(
        self, order: Order, quotes: Mapping[str, Quote], reason: str = "order", *,
        price: float | None = None, oanda_trade_id: str | None = None,
    ) -> Fill:
        """Book an order. With `price` (a real fill from OANDA) nothing is simulated: that price is used as is."""
        if price is None:
            price = self._fill_price(order.instrument, order.side, quotes[order.instrument])
        conv = quote_to_account_rate(order.instrument, quotes, self.account_ccy)
        signed = order.side.sign * order.units
        pos = self.positions.get(order.instrument)
        realised = 0.0

        def open_position(units: int) -> Position:
            return Position(
                instrument=order.instrument,
                units=units,
                avg_price=price,
                stop_loss=order.stop_loss,
                take_profit=order.take_profit,
                proposal_id=order.proposal_id,
                initial_risk=initial_risk(price, order.stop_loss, units, conv),
                oanda_trade_id=oanda_trade_id,
                **order.tags(),
            )

        if pos is None:
            self.positions[order.instrument] = open_position(signed)
        elif (pos.units > 0) == (signed > 0):
            total = pos.units + signed
            pos.avg_price = (pos.avg_price * pos.units + price * signed) / total
            pos.units = total
            pos.stop_loss = order.stop_loss or pos.stop_loss
            pos.take_profit = order.take_profit or pos.take_profit
            pos.initial_risk = initial_risk(pos.avg_price, pos.stop_loss, total, conv)  # the enlarged trade's risk
        else:
            closing = min(abs(signed), abs(pos.units))
            direction = 1 if pos.units > 0 else -1
            realised = (price - pos.avg_price) * closing * direction * conv
            self.balance += realised
            risk = pos.initial_risk * closing / abs(pos.units) if pos.initial_risk is not None else None
            self.closed_trades.append(
                ClosedTrade(
                    instrument=pos.instrument,
                    side=pos.side,
                    units=closing,
                    entry_price=pos.avg_price,
                    exit_price=price,
                    pnl=realised,
                    reason=reason,
                    opened_at=pos.opened_at,
                    proposal_id=pos.proposal_id,
                    initial_risk=risk,
                    r_multiple=realised / risk if risk else None,
                    oanda_trade_id=pos.oanda_trade_id,
                    **pos.tags(),
                )
            )
            remaining = pos.units + signed
            if remaining == 0:
                del self.positions[order.instrument]
            elif (remaining > 0) == (pos.units > 0):
                pos.units = remaining
                if risk is not None:
                    pos.initial_risk -= risk  # what is left keeps its share of the original risk
            else:  # flipped through zero: the excess opens a fresh position
                self.positions[order.instrument] = open_position(remaining)

        return Fill(
            order_id=order.id,
            instrument=order.instrument,
            side=order.side,
            units=order.units,
            price=price,
            time=utcnow(),
            realised_pnl=realised,
            oanda_trade_id=oanda_trade_id,
        )

    def settle_external(
        self, instrument: str, exit_price: float, pnl: float, reason: str, closed_at: datetime | None = None
    ) -> ClosedTrade | None:
        """Close a whole position that OANDA already closed, at OANDA's price and OANDA's realised P&L.

        The setup, gate path, conviction and initial risk stay with the trade, so R is still pnl / initial risk.
        """
        pos = self.positions.pop(instrument, None)
        if pos is None:
            return None
        self.balance += pnl
        trade = ClosedTrade(
            instrument=pos.instrument,
            side=pos.side,
            units=abs(pos.units),
            entry_price=pos.avg_price,
            exit_price=exit_price,
            pnl=pnl,
            reason=reason,
            opened_at=pos.opened_at,
            closed_at=closed_at or utcnow(),
            proposal_id=pos.proposal_id,
            initial_risk=pos.initial_risk,
            r_multiple=pnl / pos.initial_risk if pos.initial_risk else None,
            oanda_trade_id=pos.oanda_trade_id,
            **pos.tags(),
        )
        self.closed_trades.append(trade)
        return trade

    def close_position(self, instrument: str, quotes: Mapping[str, Quote], reason: str = "manual") -> Fill | None:
        pos = self.positions.get(instrument)
        if pos is None:
            return None
        side = Side.SHORT if pos.units > 0 else Side.LONG
        return self.execute(Order(instrument=instrument, side=side, units=abs(pos.units)), quotes, reason)

    def check_exits(self, quotes: Mapping[str, Quote]) -> list[Fill]:
        """Close any paper position whose stop or take profit has been touched.

        Positions mirrored on OANDA are left alone: OANDA closes those and reconciliation books the result.
        """
        fills = []
        for inst, pos in list(self.positions.items()):
            q = quotes.get(inst)
            if q is None or pos.oanda_trade_id is not None:
                continue
            px = q.bid if pos.units > 0 else q.ask
            long = pos.units > 0
            if pos.stop_loss is not None and (px <= pos.stop_loss if long else px >= pos.stop_loss):
                fills.append(self.close_position(inst, quotes, "stop_loss"))
            elif pos.take_profit is not None and (px >= pos.take_profit if long else px <= pos.take_profit):
                fills.append(self.close_position(inst, quotes, "take_profit"))
        return fills
