"""OANDA v20 REST client for prices and candles, plus agent tools built on it."""

from __future__ import annotations

from datetime import datetime
from typing import Any

import requests
from pydantic import BaseModel, Field

from agent_desk.schemas import Candle, Quote
from agent_desk.tools import Tool

HOSTS = {
    "practice": "https://api-fxpractice.oanda.com",
    "live": "https://api-fxtrade.oanda.com",
}


# Daily (and 4 hour) candles are cut at 17:00 New York, the FX market's day boundary. These are OANDA's
# defaults and what TradingView's OANDA charts use; they are sent on every request so nothing depends on a default.
DAILY_ALIGNMENT = 17
ALIGNMENT_TIMEZONE = "America/New_York"
PRICE_KEYS = {"M": "mid", "B": "bid", "A": "ask"}


class OandaError(RuntimeError):
    pass


def parse_time(raw: str) -> datetime:
    """OANDA sends nanosecond timestamps; Python handles microseconds."""
    raw = raw.replace("Z", "+00:00")
    if "." in raw:
        head, rest = raw.split(".", 1)
        frac, tz = rest[:-6], rest[-6:]
        raw = f"{head}.{frac[:6].ljust(6, '0')}{tz}"
    return datetime.fromisoformat(raw)


def parse_pricing(data: dict[str, Any]) -> dict[str, Quote]:
    quotes = {}
    for p in data.get("prices", []):
        if not p.get("bids") or not p.get("asks"):
            continue
        quotes[p["instrument"]] = Quote(
            instrument=p["instrument"],
            bid=float(p["bids"][0]["price"]),
            ask=float(p["asks"][0]["price"]),
            time=parse_time(p["time"]),
        )
    return quotes


def parse_candles(data: dict[str, Any], price: str = "M") -> list[Candle]:
    """Candles of one price component: M (mid), B (bid) or A (ask)."""
    key = PRICE_KEYS[price]
    out = []
    for c in data.get("candles", []):
        mid = c[key]
        out.append(
            Candle(
                time=parse_time(c["time"]),
                open=float(mid["o"]),
                high=float(mid["h"]),
                low=float(mid["l"]),
                close=float(mid["c"]),
                volume=int(c.get("volume", 0)),
                complete=bool(c.get("complete", True)),
            )
        )
    return out


class OandaFeed:
    def __init__(self, token: str, account_id: str, env: str = "practice", session: requests.Session | None = None):
        if env not in HOSTS:
            raise ValueError("env must be 'practice' or 'live'")
        if env == "live":
            raise ValueError("Live trading is disabled in this project. Use 'practice'.")
        self.base = HOSTS[env]
        self.account_id = account_id
        self.session = session or requests.Session()
        self.session.headers.update({"Authorization": f"Bearer {token}", "Accept-Datetime-Format": "RFC3339"})

    def _get(self, path: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        resp = self.session.get(f"{self.base}{path}", params=params, timeout=15)
        if resp.status_code >= 400:
            raise OandaError(f"OANDA {resp.status_code} on {path}: {resp.text[:200]}")
        return resp.json()

    def get_quotes(self, instruments: list[str]) -> dict[str, Quote]:
        data = self._get(f"/v3/accounts/{self.account_id}/pricing", {"instruments": ",".join(instruments)})
        return parse_pricing(data)

    def get_candles(self, instrument: str, granularity: str = "H1", count: int = 100, price: str = "M") -> list[Candle]:
        """Candles of one price component: M (mid, what the agents' features use), B (bid) or A (ask)."""
        if price not in PRICE_KEYS:
            raise ValueError("price must be M (mid), B (bid) or A (ask)")
        data = self._get(
            f"/v3/instruments/{instrument}/candles",
            {"granularity": granularity, "count": count, "price": price,
             "dailyAlignment": DAILY_ALIGNMENT, "alignmentTimezone": ALIGNMENT_TIMEZONE},
        )
        return parse_candles(data, price)

    def get_account_summary(self) -> dict[str, Any]:
        return self._get(f"/v3/accounts/{self.account_id}/summary")["account"]


# ---------------------------------------------------------------- agent tools


class CandlesArgs(BaseModel):
    instrument: str = Field(description="OANDA format, e.g. EUR_USD")
    granularity: str = Field("H4", description="M15, H1, H4 or D")
    count: int = Field(60, ge=5, le=200, description="Number of candles")


class QuoteArgs(BaseModel):
    instrument: str


def market_tools(feed: OandaFeed, allowed: list[str]) -> list[Tool]:
    def _guard(inst: str) -> str:
        inst = inst.upper().replace("/", "_")
        if inst not in allowed:
            raise ValueError(f"{inst} is outside this desk's universe {allowed}")
        return inst

    def candles(args: CandlesArgs) -> list[dict[str, Any]]:
        if args.granularity not in {"M15", "H1", "H4", "D"}:
            raise ValueError("granularity must be M15, H1, H4 or D")
        rows = feed.get_candles(_guard(args.instrument), args.granularity, args.count)
        return [
            {"t": c.time.strftime("%Y-%m-%d %H:%M"), "o": c.open, "h": c.high, "l": c.low, "c": c.close}
            for c in rows
            if c.complete
        ]

    def quote(args: QuoteArgs) -> dict[str, Any]:
        q = feed.get_quotes([_guard(args.instrument)])[args.instrument.upper()]
        return {"instrument": q.instrument, "bid": q.bid, "ask": q.ask, "mid": q.mid, "time": q.time.isoformat()}

    return [
        Tool("get_candles", "Recent completed OHLC candles (mid prices) for an instrument.", candles, CandlesArgs),
        Tool("get_quote", "Live bid/ask for an instrument.", quote, QuoteArgs),
    ]
