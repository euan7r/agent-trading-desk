"""Economic calendar: what was released (actual vs consensus vs previous) and what is coming.

Provider: Nasdaq's public economic calendar endpoint. No API key, one request
per day, and it carries actual, consensus and previous for global releases.
It is an unofficial public endpoint, so the provider sits behind a small
interface: swapping in a keyed API later means writing one class.
"""

from __future__ import annotations

import html
import json
import re
from datetime import date, datetime, time, timedelta, timezone
from typing import Protocol

from agent_desk.data.cache import DataCache, HttpGet, OfflineMiss, http_get
from agent_desk.schemas import CalendarEvent

NASDAQ_URL = "https://api.nasdaq.com/api/calendar/economicevents?date={day}"

COUNTRY_TO_CCY = {
    "united states": "USD",
    "euro zone": "EUR", "eurozone": "EUR", "euro area": "EUR", "european union": "EUR",
    "germany": "EUR", "france": "EUR", "italy": "EUR", "spain": "EUR",
    "united kingdom": "GBP",
    "japan": "JPY",
    "canada": "CAD", "australia": "AUD", "new zealand": "NZD", "switzerland": "CHF",
    "sweden": "SEK", "norway": "NOK", "china": "CNY",
}

# Releases that routinely move G10 FX. Anything else is dropped before it costs tokens.
HIGH_IMPACT = [
    "cpi", "inflation", "pce", "ppi", "payroll", "unemployment", "jobless", "employment change",
    "claimant", "average earnings", "average hourly", "wage", "gdp", "pmi", "ism ", "retail sales",
    "rate decision", "interest rate", "fomc", "fed ", "ecb", "boe", "boj", "mpc", "minutes",
    "press conference", "monetary policy", "speaks", "speech", "testif", "trade balance",
    "current account", "industrial production", "consumer confidence", "sentiment", "zew", "ifo",
    "tankan", "jolts", "durable goods", "housing starts", "tokyo core",
]

_EMPTY = {"", "-", "--", "n/a", "na", "tba", "tbd"}
_NUM = re.compile(r"^\s*([+-]?\d[\d,]*\.?\d*|[+-]?\.\d+)\s*([kmbt%]?)", re.IGNORECASE)
_SCALE = {"": 1.0, "%": 1.0, "k": 1e3, "m": 1e6, "b": 1e9, "t": 1e12}


def clean(raw: object) -> str | None:
    """Strip HTML entities and blanks. Unreleased values come back as None."""
    if raw is None:
        return None
    text = html.unescape(str(raw)).replace("\xa0", " ").strip()
    return None if text.lower() in _EMPTY else text


def parse_number(raw: str | None) -> float | None:
    """'0.3%' → 0.3, '178K' → 178000, '-1.2B' → -1.2e9. None if it is not a number."""
    if raw is None:
        return None
    m = _NUM.match(raw.replace("$", "").replace("£", "").replace("€", "").replace("¥", ""))
    if not m:
        return None
    return float(m.group(1).replace(",", "")) * _SCALE[m.group(2).lower()]


def surprise(event: CalendarEvent) -> float | None:
    """Actual minus consensus in the release's own units. Sign interpretation is the analyst's job."""
    a, c = parse_number(event.actual), parse_number(event.consensus)
    if a is None or c is None:
        return None
    return round(a - c, 6)


def is_high_impact(name: str) -> bool:
    lowered = f"{name.lower()} "
    return any(k in lowered for k in HIGH_IMPACT)


def parse_nasdaq(payload: dict, day: date) -> list[CalendarEvent]:
    rows = ((payload or {}).get("data") or {}).get("rows") or []
    out = []
    for row in rows:
        country = clean(row.get("country")) or ""
        ccy = COUNTRY_TO_CCY.get(country.lower())
        name = clean(row.get("eventName"))
        if ccy is None or name is None:
            continue
        raw_time = clean(row.get("gmt")) or ""
        m = re.match(r"^(\d{1,2}):(\d{2})$", raw_time)
        when = time(int(m.group(1)), int(m.group(2))) if m else time(0, 0)
        out.append(
            CalendarEvent(
                time=datetime.combine(day, when, tzinfo=timezone.utc),
                time_known=bool(m),
                currency=ccy,
                country=country,
                event=name,
                actual=clean(row.get("actual")),
                consensus=clean(row.get("consensus")),
                previous=clean(row.get("previous")),
                high_impact=is_high_impact(name),
            )
        )
    return out


class CalendarProvider(Protocol):
    name: str

    def fetch_day(self, day: date) -> list[CalendarEvent]: ...


class NasdaqCalendar:
    name = "nasdaq"

    def __init__(self, get: HttpGet = http_get):
        self._get = get

    def fetch_day(self, day: date) -> list[CalendarEvent]:
        return parse_nasdaq(json.loads(self._get(NASDAQ_URL.format(day=day.isoformat()))), day)


class CalendarService:
    """Fetches a window of days through the cache and splits it into released and upcoming."""

    def __init__(self, provider: CalendarProvider, cache: DataCache, currencies: list[str]):
        self.provider = provider
        self.cache = cache
        self.currencies = {c.upper() for c in currencies}

    def _day(self, day: date, today: date) -> list[CalendarEvent]:
        # Days well in the past no longer change; today and the future do.
        ttl = None if day < today - timedelta(days=1) else timedelta(hours=1)
        raw = self.cache.get(
            f"calendar:{self.provider.name}:{day.isoformat()}",
            lambda: [e.model_dump(mode="json") for e in self.provider.fetch_day(day)],
            ttl=ttl,
            stale_ok=True,
        )
        return [CalendarEvent.model_validate(e) for e in raw]

    def window(
        self, now: datetime, back_days: int = 7, forward_days: int = 7, max_events: int = 60
    ) -> tuple[list[CalendarEvent], list[CalendarEvent], list[str]]:
        """(released in the last `back_days`, scheduled in the next `forward_days`, errors)."""
        today = now.astimezone(timezone.utc).date()
        events: list[CalendarEvent] = []
        errors: list[str] = []
        for offset in range(-back_days, forward_days + 1):
            day = today + timedelta(days=offset)
            try:
                events.extend(self._day(day, today))
            except OfflineMiss:
                continue  # offline runs use whatever days were cached
            except Exception as exc:  # one bad day must not lose the rest of the window
                errors.append(f"{day}: {type(exc).__name__}: {exc}")
        events = [e for e in events if e.currency in self.currencies and e.high_impact]
        events.sort(key=lambda e: e.time)
        released = [e for e in events if e.released and e.time <= now]
        upcoming = [e for e in events if not e.released and e.time >= now - timedelta(hours=12)]
        return released[-max_events:], upcoming[:max_events], errors


def events_within(events: list[CalendarEvent], now: datetime, hours: float) -> list[CalendarEvent]:
    return [e for e in events if now <= e.time <= now + timedelta(hours=hours)]


def event_row(e: CalendarEvent) -> dict:
    """Compact form for agent context."""
    row = {
        "when": e.time.strftime("%a %d %b %H:%M UTC") if e.time_known else e.time.strftime("%a %d %b"),
        "ccy": e.currency,
        "event": e.event,
    }
    if e.released:
        row.update(actual=e.actual, consensus=e.consensus, previous=e.previous)
        s = surprise(e)
        if s is not None:
            row["actual_minus_consensus"] = s
    else:
        row.update(consensus=e.consensus, previous=e.previous)
    return row
