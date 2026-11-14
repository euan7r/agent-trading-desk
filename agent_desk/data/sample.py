"""Synthetic sample data for offline dry runs on a fresh clone.

Deterministic (seeded per instrument) and obviously fake: it exists so
`python -m agent_desk.run --once --dry-run` works before any real data has
been cached. Nothing here is a market view.
"""

from __future__ import annotations

import random
from datetime import datetime, timedelta, timezone

from agent_desk.fx import pip_size, split
from agent_desk.schemas import CalendarEvent, Candle, NewsItem, Quote

USD_VALUE = {"USD": 1.0, "EUR": 1.08, "GBP": 1.27, "JPY": 1 / 152.0, "CHF": 1.13, "AUD": 0.66, "CAD": 0.73, "NZD": 0.60}
DRIFT = {"EUR_USD": 0.00012, "GBP_USD": -0.00010, "USD_JPY": 0.00008}  # per H4 bar, as a fraction
H4_BARS = 1500


def _anchor(now: datetime | None = None) -> datetime:
    now = now or datetime.now(timezone.utc)
    return now.replace(minute=0, second=0, microsecond=0) - timedelta(hours=now.hour % 4)


def _h4_series(instrument: str, now: datetime | None = None) -> list[Candle]:
    base, quote = split(instrument)
    price = USD_VALUE[base] / USD_VALUE[quote]
    rng = random.Random(f"sample:{instrument}")
    drift = DRIFT.get(instrument, 0.0)
    vol = 0.0016
    end = _anchor(now)
    out = []
    price *= (1 - drift) ** H4_BARS  # so the series ends near today's reference price
    for i in range(H4_BARS):
        o = price
        c = o * (1 + drift + rng.gauss(0, vol))
        h = max(o, c) * (1 + abs(rng.gauss(0, vol / 2)))
        low = min(o, c) * (1 - abs(rng.gauss(0, vol / 2)))
        out.append(Candle(time=end - timedelta(hours=4 * (H4_BARS - i)), open=o, high=h, low=low, close=c, volume=1000))
        price = c
    return out


def candles(instrument: str, granularity: str = "H4", count: int = 100, now: datetime | None = None) -> list[Candle]:
    h4 = _h4_series(instrument, now)
    if granularity != "D":
        return h4[-count:]
    days = []
    for i in range(len(h4) % 6, len(h4), 6):
        chunk = h4[i : i + 6]
        days.append(
            Candle(
                time=chunk[0].time, open=chunk[0].open, high=max(c.high for c in chunk),
                low=min(c.low for c in chunk), close=chunk[-1].close, volume=6000,
            )
        )
    return days[-count:]


def quotes(instruments: list[str], now: datetime | None = None) -> dict[str, Quote]:
    out = {}
    for inst in instruments:
        last = _h4_series(inst, now)[-1].close
        half = 0.5 * pip_size(inst)
        out[inst] = Quote(instrument=inst, bid=last - half, ask=last + half, time=now or datetime.now(timezone.utc))
    return out


def calendar(now: datetime) -> tuple[list[CalendarEvent], list[CalendarEvent]]:
    def ev(days: float, ccy: str, country: str, name: str, actual=None, consensus=None, previous=None):
        return CalendarEvent(
            time=now + timedelta(days=days), currency=ccy, country=country, event=f"[SAMPLE] {name}",
            actual=actual, consensus=consensus, previous=previous, high_impact=True,
        )

    released = [
        ev(-5, "USD", "United States", "CPI m/m", "0.2%", "0.3%", "0.3%"),
        ev(-4, "GBP", "United Kingdom", "GDP m/m", "-0.1%", "0.1%", "0.2%"),
        ev(-3, "EUR", "Euro Zone", "Flash Manufacturing PMI", "49.8", "48.9", "48.6"),
        ev(-2, "USD", "United States", "Retail Sales m/m", "0.1%", "0.4%", "0.6%"),
        ev(-1, "JPY", "Japan", "National Core CPI y/y", "2.4%", "2.6%", "2.7%"),
    ]
    upcoming = [
        ev(0.5, "USD", "United States", "FOMC Minutes"),
        ev(2, "GBP", "United Kingdom", "CPI y/y", None, "2.9%", "3.1%"),
        ev(4, "EUR", "Euro Zone", "ECB President speaks"),
    ]
    return released, upcoming


def news(now: datetime) -> list[NewsItem]:
    def item(hours: float, source: str, title: str):
        return NewsItem(source=source, title=f"[SAMPLE] {title}", published=now - timedelta(hours=hours))

    return [
        item(3, "Federal Reserve", "Governor says further easing depends on labour market data"),
        item(9, "ECB", "Council member sees rates on hold while services inflation stays firm"),
        item(20, "Bank of England", "MPC member flags weaker growth and downside risks to demand"),
        item(30, "Bank of Japan", "Board in no rush to raise rates after softer inflation print"),
    ]
