import pytest

from agent_desk.broker import PaperBroker
from agent_desk.schemas import Order, Side
from agent_desk.state import load_broker, save_broker
from agent_desk.storage import EventLog


def test_fresh_database_starts_a_new_book(tmp_path):
    log = EventLog(tmp_path / "desk.db")
    broker, day = load_broker(log, "GBP", 100_000, 0.2)
    assert (broker.balance, broker.positions, day, broker.slippage_pips) == (100_000, {}, None, 0.2)


def test_book_survives_a_restart(tmp_path, quotes):
    path = tmp_path / "desk.db"
    log = EventLog(path)
    broker = PaperBroker("GBP", 100_000)
    broker.execute(Order(instrument="EUR_USD", side=Side.LONG, units=20_000, stop_loss=1.07, take_profit=1.10, proposal_id="prop_1"), quotes)
    broker.execute(Order(instrument="USD_JPY", side=Side.SHORT, units=10_000), quotes)
    broker.execute(Order(instrument="USD_JPY", side=Side.LONG, units=4_000), quotes)  # realises a small loss
    broker.day_start_equity = 99_500.0
    save_broker(log, broker, "2026-11-13")
    log.close()

    restored, day = load_broker(EventLog(path), "GBP", 100_000)
    assert day == "2026-11-13"
    assert restored.balance == pytest.approx(broker.balance) and restored.balance != 100_000
    assert restored.day_start_equity == 99_500.0
    eur = restored.positions["EUR_USD"]
    assert (eur.units, eur.avg_price, eur.stop_loss, eur.take_profit, eur.proposal_id) == (20_000, 1.0801, 1.07, 1.10, "prop_1")
    assert eur.opened_at == broker.positions["EUR_USD"].opened_at
    assert restored.positions["USD_JPY"].units == -6_000
    assert restored.snapshot(quotes).equity == pytest.approx(broker.snapshot(quotes).equity)


def test_save_keeps_the_trading_day_when_not_given(tmp_path):
    log = EventLog(tmp_path / "desk.db")
    broker = PaperBroker("GBP", 100_000)
    save_broker(log, broker, "2026-11-13")
    save_broker(log, broker)
    assert load_broker(log, "GBP", 100_000)[1] == "2026-11-13"


def test_account_currency_mismatch_is_refused(tmp_path):
    log = EventLog(tmp_path / "desk.db")
    save_broker(log, PaperBroker("GBP", 100_000), "2026-11-13")
    with pytest.raises(ValueError, match="GBP"):
        load_broker(log, "USD", 100_000)
