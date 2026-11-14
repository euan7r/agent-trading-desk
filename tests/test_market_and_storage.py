from agent_desk.config import load_settings
from agent_desk.market import parse_candles, parse_pricing, parse_time
from agent_desk.schemas import ClosedTrade, PortfolioSnapshot, Side, utcnow
from agent_desk.storage import EventLog

PRICING = {
    "prices": [
        {
            "instrument": "EUR_USD",
            "time": "2026-11-13T21:59:58.123456789Z",
            "bids": [{"price": "1.08001", "liquidity": 1000000}],
            "asks": [{"price": "1.08013", "liquidity": 1000000}],
        }
    ]
}

CANDLES = {
    "instrument": "EUR_USD",
    "granularity": "H1",
    "candles": [
        {"complete": True, "volume": 812, "time": "2026-11-13T20:00:00.000000000Z",
         "mid": {"o": "1.08010", "h": "1.08100", "l": "1.07950", "c": "1.08050"}},
    ],
}


def test_parse_nanosecond_time():
    t = parse_time("2026-11-13T21:59:58.123456789Z")
    assert t.microsecond == 123456 and t.utcoffset().total_seconds() == 0


def test_parse_pricing_and_candles():
    q = parse_pricing(PRICING)["EUR_USD"]
    assert q.bid == 1.08001 and round(q.spread, 5) == 0.00012
    c = parse_candles(CANDLES)[0]
    assert c.close == 1.0805 and c.volume == 812


def test_event_log_round_trip():
    log = EventLog(":memory:", run_id="r1")
    log.log(type="risk_verdict", desk="fx", agent="risk_engine", payload={"approved": False})
    log.record_snapshot(PortfolioSnapshot(balance=1, unrealised_pnl=0, equity=1, day_start_equity=1, positions=[]))
    log.record_closed_trade(ClosedTrade(
        instrument="EUR_USD", side=Side.LONG, units=1000, entry_price=1.08, exit_price=1.09,
        pnl=8.0, reason="take_profit", opened_at=utcnow(),
    ))
    ev = log.recent_events()[0]
    assert ev["run_id"] == "r1" and ev["payload"] == {"approved": False}
    assert len(log.equity_curve()) == 1
    assert log.closed_trades()[0]["pnl"] == 8.0


def test_settings_load_from_repo_config(tmp_path):
    s = load_settings(env_file=tmp_path / "missing.env")
    assert s.account.currency == "GBP"
    assert "EUR_USD" in s.universe.instruments
    assert s.risk.daily_loss_limit_pct > 0
