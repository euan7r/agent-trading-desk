"""Telegram alerts with a fake HTTP post. No network."""

from datetime import datetime, timezone

import pytest

from agent_desk import alerts
from agent_desk.config import load_settings
from agent_desk.schemas import ClosedTrade, Setup, Side

T0 = datetime(2026, 11, 16, 13, 0, tzinfo=timezone.utc)


class Resp:
    def __init__(self, status=200):
        self.status_code = status


def test_send_posts_to_the_bot_api():
    calls = []
    n = alerts.TelegramNotifier("123:ABC", "42", post=lambda url, **kw: calls.append((url, kw)) or Resp())
    assert n.send("hello") is True and n.last_error is None
    url, kw = calls[0]
    assert url == "https://api.telegram.org/bot123:ABC/sendMessage"
    assert kw["json"]["chat_id"] == "42" and kw["json"]["text"] == "hello" and kw["timeout"] == 10.0
    n.send("x" * 5000)
    assert len(calls[1][1]["json"]["text"]) == alerts.MAX_LEN


def test_failures_never_raise_and_never_leak_the_token():
    def boom(url, **kw):
        raise ConnectionError(f"could not reach {url}")

    n = alerts.TelegramNotifier("123:SECRET", "42", post=boom)
    assert n.send("hello") is False
    assert n.last_error == "ConnectionError" and "SECRET" not in n.last_error
    n = alerts.TelegramNotifier("123:SECRET", "42", post=lambda url, **kw: Resp(401))
    assert n.send("hello") is False and n.last_error == "Telegram answered 401"


def test_alerts_are_off_when_keys_are_missing(tmp_path, monkeypatch):
    assert alerts.make_notifier("", "") is None and alerts.make_notifier("123:ABC", "") is None
    assert alerts.make_notifier("", "42") is None
    assert isinstance(alerts.make_notifier("123:ABC", "42"), alerts.TelegramNotifier)
    with pytest.raises(ValueError):
        alerts.TelegramNotifier("", "42")

    for key in ("TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID"):
        monkeypatch.delenv(key, raising=False)
    secrets = load_settings(env_file=tmp_path / "missing.env").secrets
    assert secrets.telegram_bot_token == "" and secrets.telegram_chat_id == ""
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", " 123:ABC ")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "42")
    secrets = load_settings(env_file=tmp_path / "missing.env").secrets
    assert (secrets.telegram_bot_token, secrets.telegram_chat_id) == ("123:ABC", "42")
    assert "123:ABC" not in repr(load_settings(env_file=tmp_path / "missing.env"))  # secrets stay out of reprs


def test_message_text():
    trade = ClosedTrade(instrument="EUR_USD", side=Side.LONG, units=46_000, entry_price=1.07182, exit_price=1.08914,
                        pnl=631.4, reason="take_profit", opened_at=T0, setup=Setup.FAKEOUT, initial_risk=296.0,
                        r_multiple=2.133)
    text = alerts.trade_closed(trade, "GBP")
    assert "TRADE CLOSED EUR_USD long 46,000 (take_profit)" in text and "+631.40 GBP | +2.13R | setup fakeout" in text
    assert "R n/a" in alerts.trade_closed(trade.model_copy(update={"r_multiple": None}), "GBP")
    assert "KILL SWITCH" in alerts.kill_switch(-2100.0, 2000.0, "GBP") and "-2,000.00" in alerts.kill_switch(-2100.0, 2000.0, "GBP")
    assert alerts.cycle_error("macro", "TimeoutError: slow").startswith("CYCLE ERROR at macro: TimeoutError")
    assert len(alerts.cycle_error("x", "y" * 5000)) == 600
