import pytest

from agent_desk.broker import PaperBroker
from agent_desk.schemas import Order, Quote, Side


@pytest.fixture
def broker():
    return PaperBroker("GBP", 100_000, slippage_pips=0.0)


def test_buy_fills_at_ask_sell_at_bid(broker, quotes):
    f = broker.execute(Order(instrument="EUR_USD", side=Side.LONG, units=10_000), quotes)
    assert f.price == 1.0801
    f2 = broker.execute(Order(instrument="GBP_USD", side=Side.SHORT, units=10_000), quotes)
    assert f2.price == 1.2500


def test_slippage_is_adverse(quotes):
    b = PaperBroker("GBP", 100_000, slippage_pips=0.5)
    assert b.execute(Order(instrument="EUR_USD", side=Side.LONG, units=1000), quotes).price == pytest.approx(1.08015)
    assert b.execute(Order(instrument="USD_JPY", side=Side.SHORT, units=1000), quotes).price == pytest.approx(149.995)


def test_round_trip_pnl_in_gbp(broker, quotes):
    broker.execute(Order(instrument="EUR_USD", side=Side.LONG, units=100_000), quotes)
    quotes["EUR_USD"] = Quote(instrument="EUR_USD", bid=1.0851, ask=1.0852)
    fill = broker.close_position("EUR_USD", quotes)
    expected_usd = (1.0851 - 1.0801) * 100_000  # 500 USD
    assert fill.realised_pnl == pytest.approx(expected_usd / quotes["GBP_USD"].mid)
    assert broker.balance == pytest.approx(100_000 + fill.realised_pnl)
    assert broker.positions == {}
    assert len(broker.closed_trades) == 1


def test_unrealised_includes_spread_cost(broker, quotes):
    broker.execute(Order(instrument="EUR_USD", side=Side.LONG, units=100_000), quotes)
    snap = broker.snapshot(quotes)
    assert snap.unrealised_pnl < 0  # opened at ask, marked at bid
    assert snap.equity == pytest.approx(snap.balance + snap.unrealised_pnl)


def test_adding_averages_price(broker, quotes):
    broker.execute(Order(instrument="EUR_USD", side=Side.LONG, units=10_000), quotes)
    quotes["EUR_USD"] = Quote(instrument="EUR_USD", bid=1.0820, ask=1.0821)
    broker.execute(Order(instrument="EUR_USD", side=Side.LONG, units=10_000), quotes)
    pos = broker.positions["EUR_USD"]
    assert pos.units == 20_000
    assert pos.avg_price == pytest.approx(1.0811)


def test_flip_through_zero(broker, quotes):
    broker.execute(Order(instrument="EUR_USD", side=Side.LONG, units=10_000), quotes)
    broker.execute(Order(instrument="EUR_USD", side=Side.SHORT, units=25_000), quotes)
    pos = broker.positions["EUR_USD"]
    assert pos.units == -15_000
    assert pos.avg_price == 1.0800


def test_stop_and_take_profit(broker, quotes):
    broker.execute(
        Order(instrument="EUR_USD", side=Side.LONG, units=10_000, stop_loss=1.0780, take_profit=1.0850), quotes
    )
    broker.execute(
        Order(instrument="USD_JPY", side=Side.SHORT, units=10_000, stop_loss=151.0, take_profit=149.0), quotes
    )
    quotes["EUR_USD"] = Quote(instrument="EUR_USD", bid=1.0779, ask=1.0780)  # stop hit
    quotes["USD_JPY"] = Quote(instrument="USD_JPY", bid=148.98, ask=149.00)  # target hit
    fills = broker.check_exits(quotes)
    assert len(fills) == 2
    reasons = {t.instrument: t.reason for t in broker.closed_trades}
    assert reasons == {"EUR_USD": "stop_loss", "USD_JPY": "take_profit"}
    assert broker.positions == {}
