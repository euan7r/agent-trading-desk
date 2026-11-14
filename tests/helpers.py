"""Shared test doubles: scripted LLM replies, an offline market feed, a ready made orchestrator."""

from __future__ import annotations

from datetime import datetime, timezone

from agent_desk.config import Settings
from agent_desk.data import sample
from agent_desk.data.cache import DataCache
from agent_desk.data.calendar import CalendarService
from agent_desk.data.market import CachedFeed
from agent_desk.data.news import NewsService
from agent_desk.llm.base import LLMResponse, ToolUseBlock, Usage
from agent_desk.market import OandaError
from agent_desk.oanda_trading import OandaTrade, OrderRejected
from agent_desk.orchestrator import Orchestrator
from agent_desk.schemas import CalendarEvent
from agent_desk.storage import EventLog

NOW = datetime(2026, 11, 11, 13, 5, tzinfo=timezone.utc)  # a Wednesday, just after the New York open


def submit(payload: dict, tokens: tuple[int, int] = (1000, 200)) -> LLMResponse:
    return LLMResponse([ToolUseBlock("t", "submit_result", payload)], "tool_use", "claude-sonnet-test", Usage(*tokens))


class SampleFeed:
    """Deterministic synthetic prices, counted so tests can prove nothing else was called."""

    def __init__(self, now: datetime = NOW, quote_time: datetime | None = None):
        self.now, self.quote_time, self.calls = now, quote_time, 0

    def get_quotes(self, instruments):
        self.calls += 1
        quotes = sample.quotes(instruments, self.now)
        if self.quote_time:
            quotes = {k: q.model_copy(update={"time": self.quote_time}) for k, q in quotes.items()}
        return quotes

    def get_candles(self, instrument, granularity="H1", count=100):
        self.calls += 1
        if instrument == "BROKEN":
            raise ConnectionError("candles down")
        return sample.candles(instrument, granularity, count, self.now)


class SampleCalendar:
    name = "sample"

    def __init__(self, now: datetime = NOW):
        self.released, self.upcoming = sample.calendar(now)

    def fetch_day(self, day) -> list[CalendarEvent]:
        return [e for e in self.released + self.upcoming if e.time.date() == day]


def make_desk(llm, tmp_path, *, settings: Settings | None = None, feed=None, now: datetime = NOW, playbook: str = "rules",
              venue=None, notifier=None):
    settings = settings or Settings()
    log = EventLog(tmp_path / "desk.db")
    cache = DataCache(log, now=lambda: now)
    feed = feed or SampleFeed(now)
    desk = Orchestrator(
        settings, llm, CachedFeed(feed, cache),
        CalendarService(SampleCalendar(now), cache, settings.data.currencies),
        NewsService({}, cache), log, playbook=playbook, now=lambda: now, venue=venue, notifier=notifier,
    )
    return desk, log, feed


# ---------------------------------------------------------------- canned agent outputs

BRIEF = {
    "releases": [{"event": "CPI m/m", "currency": "USD", "kind": "surprise", "impulse": "bearish", "note": "Soft print."}],
    "impulses": [
        {"currency": c, "impulse": i, "strength": 0.6, "rate_expectations": "cut priced", "summary": f"{c} {i}"}
        for c, i in [("USD", "bearish"), ("EUR", "bullish"), ("GBP", "neutral"), ("JPY", "neutral")]
    ],
    "upcoming_risk_events": ["FOMC Minutes"],
    "summary": "Dollar soft after a CPI miss; euro data firming.",
}


def macro_views(**bias_by_pair) -> dict:
    """macro_views(EUR_USD=("long", 0.8))"""
    return {"views": [
        {"instrument": pair, "bias": bias, "conviction": conv,
         "thesis": f"Rate differentials favour a {bias} position in {pair}.",
         "catalysts": ["FOMC Minutes"], "invalidation": "A hot US data print"}
        for pair, (bias, conv) in bias_by_pair.items()
    ]}


def technical(bias: str, mid: float | None = None, atr: float = 0.008, conviction: float = 0.7,
              setup: str = "trend_continuation") -> dict:
    if bias == "neutral":
        return {"bias": "neutral", "setup": "none", "conviction": 0.2, "reasoning": "No playbook setup present."}
    sign = 1 if bias == "long" else -1
    return {
        "bias": bias, "setup": setup, "conviction": conviction,
        "entry_low": mid - 0.1 * atr, "entry_high": mid + 0.1 * atr,
        "stop": mid - sign * atr, "target": mid + sign * 2.5 * atr,
        "reasoning": "Higher highs and higher lows, pullback into the 20 EMA.",
    }


def critique(verdict: str = "proceed", penalty: float = 0.05) -> dict:
    return {"counter_arguments": ["The move may already be priced in."], "conviction_penalty": penalty, "verdict": verdict}


def structure(side: str, mid: float, atr: float = 0.008, action: str = "enter_now") -> dict:
    sign = 1 if side == "long" else -1
    return {"action": action, "entry": mid, "stop": mid - sign * atr, "target": mid + sign * 2.5 * atr,
            "rationale": "Stop beyond the last swing, target at the range high."}


def review(decision: str = "approve", mult: float = 1.0) -> dict:
    return {"decision": decision, "size_multiplier": mult, "reasons": ["Event risk in the next 24 hours."]}


# ---------------------------------------------------------------- fake OANDA practice account and fake alerts


class FakeOanda:
    """An in-memory stand-in for the OANDA practice account. No network."""

    def __init__(self, quotes, currency: str = "GBP"):
        self.quotes, self.currency = quotes, currency
        self.trades: dict[str, OandaTrade] = {}
        self.orders: list[dict] = []
        self.down = False            # every call raises, as if OANDA were unreachable
        self.orders_down = False     # only order placement raises
        self.reject: str | None = None
        self._next = 100

    def _check(self):
        if self.down:
            raise ConnectionError("OANDA unreachable")

    def account_currency(self) -> str:
        self._check()
        return self.currency

    def place_market_order(self, instrument, units, stop_loss, take_profit, client_id):
        self._check()
        self.orders.append({"instrument": instrument, "units": units, "stop_loss": stop_loss,
                            "take_profit": take_profit, "client_id": client_id})
        if self.orders_down:
            raise ConnectionError("order endpoint timed out")
        if self.reject:
            raise OrderRejected(self.reject)
        q = self.quotes[instrument]
        return self.add(instrument, units, q.ask if units > 0 else q.bid, stop_loss, take_profit, client_id)

    def add(self, instrument, units, price, stop_loss=None, take_profit=None, client_id=None) -> OandaTrade:
        self._next += 1
        trade = OandaTrade(id=str(self._next), instrument=instrument, state="OPEN", units=units, current_units=units,
                           price=price, open_time=NOW, stop_loss=stop_loss, take_profit=take_profit, client_id=client_id)
        self.trades[trade.id] = trade
        return trade

    def close(self, trade_id: str, price: float, realized_pl: float, reason: str = "stop_loss", when: datetime | None = None):
        self.trades[trade_id] = self.trades[trade_id].model_copy(update={
            "state": "CLOSED", "current_units": 0, "close_price": price, "realized_pl": realized_pl,
            "close_reason": reason, "close_time": when or NOW})

    def open_trades(self):
        self._check()
        return [t for t in self.trades.values() if t.is_open]

    def closed_trades(self, count: int = 50):
        self._check()
        return [t for t in self.trades.values() if not t.is_open][-count:]

    def get_trade(self, trade_id: str):
        self._check()
        if trade_id not in self.trades:
            raise OandaError(f"OANDA 404: no trade {trade_id}")
        return self.trades[trade_id]


class FakeNotifier:
    def __init__(self, works: bool = True):
        self.sent: list[str] = []
        self.works = works
        self.last_error = None if works else "Telegram answered 401"

    def send(self, text: str) -> bool:
        self.sent.append(text)
        return self.works
