import pytest

from agent_desk.broker import PaperBroker
from agent_desk.schemas import GateOutcome, Order, Quote, Setup, Side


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


# ---------------------------------------------------------------- setup attribution


def tagged(**kw):
    base = dict(instrument="EUR_USD", side=Side.LONG, units=10_000, stop_loss=1.0780, take_profit=1.0850,
                setup=Setup.PIN_BAR_REJECTION, gate_path=GateOutcome.AGREE, conviction=0.72,
                advocate_reduced=True, officer_reduced=False)
    return Order(**{**base, **kw})


def test_tags_and_initial_risk_ride_from_order_to_position_to_closed_trade(broker, quotes):
    broker.execute(tagged(), quotes)
    conv = 1 / quotes["GBP_USD"].mid
    pos = broker.positions["EUR_USD"]
    assert pos.tags() == tagged().tags()
    risk = pos.initial_risk
    assert risk == pytest.approx((1.0801 - 1.0780) * 10_000 * conv)  # fill to stop, in GBP

    quotes["EUR_USD"] = Quote(instrument="EUR_USD", bid=1.0850, ask=1.0851)
    broker.check_exits(quotes)
    trade = broker.closed_trades[0]
    assert (trade.setup, trade.gate_path, trade.conviction) == (Setup.PIN_BAR_REJECTION, GateOutcome.AGREE, 0.72)
    assert trade.advocate_reduced and not trade.officer_reduced
    assert trade.initial_risk == pytest.approx(risk)
    assert trade.r_multiple == pytest.approx(49 / 21)  # +49 pips against 21 pips risked


def test_stopped_trade_is_about_minus_one_r(broker, quotes):
    broker.execute(tagged(), quotes)
    quotes["EUR_USD"] = Quote(instrument="EUR_USD", bid=1.0779, ask=1.0780)  # one pip past the stop
    broker.check_exits(quotes)
    assert broker.closed_trades[0].r_multiple == pytest.approx(-22 / 21)


def test_partial_close_splits_the_initial_risk(broker, quotes):
    broker.execute(tagged(), quotes)
    full = broker.positions["EUR_USD"].initial_risk
    quotes["EUR_USD"] = Quote(instrument="EUR_USD", bid=1.0822, ask=1.0823)
    broker.execute(Order(instrument="EUR_USD", side=Side.SHORT, units=4_000), quotes)
    part = broker.closed_trades[0]
    assert part.initial_risk == pytest.approx(full * 0.4) and part.r_multiple == pytest.approx(1.0)
    assert broker.positions["EUR_USD"].initial_risk == pytest.approx(full * 0.6)
    broker.close_position("EUR_USD", quotes)
    assert broker.closed_trades[1].r_multiple == pytest.approx(1.0)
    assert broker.closed_trades[1].setup is Setup.PIN_BAR_REJECTION


def test_no_stop_means_no_r_multiple(broker, quotes):
    broker.execute(Order(instrument="EUR_USD", side=Side.LONG, units=10_000), quotes)
    assert broker.positions["EUR_USD"].initial_risk is None
    broker.close_position("EUR_USD", quotes)
    trade = broker.closed_trades[0]
    assert trade.r_multiple is None and trade.setup is Setup.NONE and trade.gate_path is None
