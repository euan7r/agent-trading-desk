"""The OANDA practice order client: request bodies and reply parsing. A fake HTTP session, no network."""

import pytest

from agent_desk.market import OandaError, OandaFeed
from agent_desk.oanda_trading import (
    CLIENT_TAG,
    OandaTrader,
    OrderRejected,
    order_body,
    parse_order_response,
    parse_trade,
    price_str,
)


class Resp:
    def __init__(self, status: int, payload: dict):
        self.status_code, self._payload, self.text = status, payload, str(payload)

    def json(self):
        return self._payload


class FakeSession:
    """Records every request and answers from a script. Never opens a socket."""

    def __init__(self, replies: list[Resp]):
        self.replies, self.calls, self.headers = list(replies), [], {}

    def _next(self, method, url, **kw):
        self.calls.append({"method": method, "url": url, **kw})
        return self.replies.pop(0)

    def get(self, url, params=None, timeout=None):
        return self._next("GET", url, params=params)

    def post(self, url, json=None, timeout=None):
        return self._next("POST", url, json=json)


FILL = {
    "orderCreateTransaction": {"id": "10", "type": "MARKET_ORDER"},
    "orderFillTransaction": {
        "id": "11", "time": "2026-11-16T13:00:01.123456789Z", "price": "1.07181",
        "tradeOpened": {"tradeID": "11", "units": "46000", "price": "1.07182"},
    },
}
OPEN_TRADE = {
    "id": "11", "instrument": "EUR_USD", "price": "1.07182", "openTime": "2026-11-16T13:00:01.123456789Z",
    "state": "OPEN", "initialUnits": "46000", "currentUnits": "46000", "realizedPL": "0.0000",
    "clientExtensions": {"id": "prop_abc", "tag": CLIENT_TAG},
    "stopLossOrder": {"id": "12", "price": "1.06371", "state": "PENDING"},
    "takeProfitOrder": {"id": "13", "price": "1.08914", "state": "PENDING"},
}
STOPPED_TRADE = {
    **OPEN_TRADE, "state": "CLOSED", "currentUnits": "0", "realizedPL": "-298.4500",
    "averageClosePrice": "1.06369", "closeTime": "2026-11-17T02:14:00.000000000Z",
    "stopLossOrder": {"id": "12", "price": "1.06371", "state": "FILLED"},
    "takeProfitOrder": {"id": "13", "price": "1.08914", "state": "CANCELLED"},
}


def trader(replies):
    session = FakeSession(replies)
    return OandaTrader("token", "101-004-1234567-001", "practice", session=session), session


# ---------------------------------------------------------------- practice only


@pytest.mark.parametrize("env", ["live", "LIVE", "prod", "", "fxtrade"])
def test_anything_but_practice_is_refused(env):
    with pytest.raises(ValueError):
        OandaTrader("token", "acct", env, session=FakeSession([]))
    with pytest.raises(ValueError):
        OandaFeed("token", "acct", env, session=FakeSession([]))


def test_orders_only_ever_go_to_the_practice_host():
    t, session = trader([Resp(201, FILL)])
    t.place_market_order("EUR_USD", 46_000, 1.06371, 1.08914, "prop_abc")
    assert session.calls[0]["url"] == "https://api-fxpractice.oanda.com/v3/accounts/101-004-1234567-001/orders"
    t.base = "https://api-fxtrade.oanda.com"  # even if something rewrote the host afterwards, a new client refuses
    with pytest.raises(ValueError):
        OandaTrader("token", "acct", "live")


# ---------------------------------------------------------------- request body


def test_market_order_body_has_stop_and_target_on_fill():
    body = order_body("EUR_USD", -46_000, 1.0637149, 1.089, "prop_abc")["order"]
    assert body["type"] == "MARKET" and body["units"] == "-46000" and body["timeInForce"] == "FOK"
    assert body["stopLossOnFill"] == {"price": "1.06371", "timeInForce": "GTC"}
    assert body["takeProfitOnFill"] == {"price": "1.08900", "timeInForce": "GTC"}
    assert body["clientExtensions"] == body["tradeClientExtensions"] == {"id": "prop_abc", "tag": CLIENT_TAG}
    bare = order_body("EUR_USD", 1000, None, None, None)["order"]
    assert "stopLossOnFill" not in bare and "takeProfitOnFill" not in bare and "clientExtensions" not in bare
    with pytest.raises(ValueError):
        order_body("EUR_USD", 0, None, None, None)


def test_prices_use_the_precision_oanda_accepts():
    assert price_str("EUR_USD", 1.0637149) == "1.06371" and price_str("USD_JPY", 151.23456) == "151.235"
    assert order_body("USD_JPY", 1000, 150.1, 153.0, None)["order"]["stopLossOnFill"]["price"] == "150.100"


# ---------------------------------------------------------------- replies


def test_filled_order_becomes_a_trade():
    t, session = trader([Resp(201, FILL)])
    trade = t.place_market_order("EUR_USD", 46_000, 1.06371, 1.08914, "prop_abc")
    assert (trade.id, trade.units, trade.price, trade.state) == ("11", 46_000, 1.07182, "OPEN")
    assert (trade.stop_loss, trade.take_profit, trade.client_id) == (1.06371, 1.08914, "prop_abc")
    sent = session.calls[0]["json"]["order"]
    assert sent["instrument"] == "EUR_USD" and sent["units"] == "46000"


@pytest.mark.parametrize("status,payload,reason", [
    (201, {"orderCancelTransaction": {"reason": "MARKET_HALTED"}}, "MARKET_HALTED"),
    (400, {"orderRejectTransaction": {"rejectReason": "STOP_LOSS_ON_FILL_LOSS"}}, "STOP_LOSS_ON_FILL_LOSS"),
    (201, {"orderFillTransaction": {"time": "2026-11-16T13:00:01Z", "price": "1.07"}}, "without opening a trade"),
])
def test_refused_orders_raise_order_rejected(status, payload, reason):
    t, _ = trader([Resp(status, payload)])
    with pytest.raises(OrderRejected, match=reason):
        t.place_market_order("EUR_USD", 1000, 1.06, 1.09, None)


def test_server_errors_are_not_rejections():
    t, _ = trader([Resp(503, {"errorMessage": "maintenance"})])
    with pytest.raises(OandaError) as exc:
        t.place_market_order("EUR_USD", 1000, 1.06, 1.09, None)
    assert not isinstance(exc.value, OrderRejected)  # unavailable, so the desk falls back to paper


def test_parse_open_and_closed_trades():
    open_ = parse_trade(OPEN_TRADE)
    assert open_.is_open and open_.current_units == 46_000 and open_.client_id == "prop_abc"
    assert (open_.stop_loss, open_.take_profit, open_.close_reason) == (1.06371, 1.08914, None)

    stopped = parse_trade(STOPPED_TRADE)
    assert not stopped.is_open and stopped.units == 46_000 and stopped.current_units == 0
    assert (stopped.realized_pl, stopped.close_price, stopped.close_reason) == (-298.45, 1.06369, "stop_loss")
    assert stopped.close_time.day == 17

    target = parse_trade({**STOPPED_TRADE, "stopLossOrder": {"price": "1.06371", "state": "CANCELLED"},
                          "takeProfitOrder": {"price": "1.08914", "state": "FILLED"}})
    manual = parse_trade({**STOPPED_TRADE, "stopLossOrder": {"price": "1.06371", "state": "CANCELLED"}})
    short = parse_trade({**OPEN_TRADE, "initialUnits": "-9000", "currentUnits": "-9000"})
    assert (target.close_reason, manual.close_reason, short.units) == ("take_profit", "closed_on_oanda", -9000)
    assert parse_order_response(FILL, "EUR_USD", None, None, None).id == "11"


def test_trade_lookups_hit_the_right_endpoints():
    t, session = trader([Resp(200, {"trades": [OPEN_TRADE]}), Resp(200, {"trades": [STOPPED_TRADE]}),
                         Resp(200, {"trade": STOPPED_TRADE}), Resp(200, {"account": {"currency": "GBP"}})])
    assert [x.id for x in t.open_trades()] == ["11"]
    assert t.closed_trades(25)[0].close_reason == "stop_loss"
    assert t.get_trade("11").realized_pl == -298.45
    assert t.account_currency() == "GBP"
    urls = [c["url"].split("/v3/accounts/101-004-1234567-001")[1] for c in session.calls]
    assert urls == ["/openTrades", "/trades", "/trades/11", "/summary"]
    assert session.calls[1]["params"] == {"state": "CLOSED", "count": 25}
    assert all(c["method"] == "GET" for c in session.calls)
