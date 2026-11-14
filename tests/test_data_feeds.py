from datetime import date, datetime, timedelta, timezone

import pytest

from agent_desk.data.cache import DataCache, OfflineMiss
from agent_desk.data.calendar import (
    CalendarService,
    NasdaqCalendar,
    event_row,
    events_within,
    is_high_impact,
    parse_nasdaq,
    parse_number,
    surprise,
)
from agent_desk.data.news import NewsService, parse_feed
from agent_desk.schemas import CalendarEvent
from agent_desk.storage import EventLog

NOW = datetime(2026, 11, 13, 14, 0, tzinfo=timezone.utc)

NASDAQ = {
    "data": {
        "rows": [
            {"gmt": "13:30", "country": "United States", "eventName": "CPI m/m", "actual": "0.2%", "consensus": "0.3%", "previous": "0.3%"},
            {"gmt": "07:00", "country": "United Kingdom", "eventName": "GDP q/q", "actual": "&nbsp;", "consensus": "0.1%", "previous": "0.2%"},
            {"gmt": "All Day", "country": "Japan", "eventName": "BoJ Rate Decision", "actual": "", "consensus": "-", "previous": "0.50%"},
            {"gmt": "09:00", "country": "Brazil", "eventName": "CPI", "actual": "1", "consensus": "1", "previous": "1"},
            {"gmt": "10:00", "country": "Germany", "eventName": "Wholesale Prices", "actual": "0.1%", "consensus": "0.1%", "previous": "0.0%"},
        ]
    }
}


def test_parse_nasdaq_maps_countries_and_blanks():
    events = parse_nasdaq(NASDAQ, date(2026, 11, 13))
    assert [e.currency for e in events] == ["USD", "GBP", "JPY", "EUR"]  # Brazil dropped
    cpi, gdp, boj, de = events
    assert cpi.released and cpi.time == datetime(2026, 11, 13, 13, 30, tzinfo=timezone.utc)
    assert gdp.actual is None and not gdp.released
    assert boj.time_known is False and boj.consensus is None and boj.high_impact
    assert de.high_impact is False
    assert parse_nasdaq({"data": None}, date(2026, 11, 13)) == []


@pytest.mark.parametrize("raw,expected", [
    ("0.3%", 0.3), ("-0.1%", -0.1), ("178K", 178_000), ("-1.2B", -1.2e9), ("1,250", 1250), ("$4.5M", 4.5e6),
    ("49.8", 49.8), (None, None), ("n/a", None), ("Hold", None),
])
def test_parse_number(raw, expected):
    assert parse_number(raw) == (pytest.approx(expected) if expected is not None else None)


def test_surprise_is_actual_minus_consensus():
    e = parse_nasdaq(NASDAQ, date(2026, 11, 13))[0]
    assert surprise(e) == pytest.approx(-0.1)
    assert event_row(e)["actual_minus_consensus"] == pytest.approx(-0.1)
    assert "actual" not in event_row(parse_nasdaq(NASDAQ, date(2026, 11, 13))[1])


def test_high_impact_keywords():
    assert is_high_impact("Non Farm Payrolls") and is_high_impact("ISM Manufacturing PMI")
    assert not is_high_impact("3-Month Bill Auction")


class FakeProvider:
    name = "fake"

    def __init__(self):
        self.calls = []

    def fetch_day(self, day):
        self.calls.append(day)
        if day == date(2026, 11, 10):
            raise ConnectionError("boom")
        when = datetime(day.year, day.month, day.day, 13, 30, tzinfo=timezone.utc)
        past = when <= NOW
        return [
            CalendarEvent(time=when, currency="USD", country="United States", event="CPI m/m",
                          actual="0.2%" if past else None, consensus="0.3%", high_impact=True),
            CalendarEvent(time=when, currency="USD", country="United States", event="Bill Auction", high_impact=False),
            CalendarEvent(time=when, currency="CAD", country="Canada", event="CPI m/m", high_impact=True),
        ]


def test_calendar_window_splits_filters_and_caches():
    log = EventLog(":memory:")
    provider = FakeProvider()
    svc = CalendarService(provider, DataCache(log, now=lambda: NOW), ["USD", "EUR"])
    released, upcoming, errors = svc.window(NOW, back_days=7, forward_days=7)
    assert len(provider.calls) == 15
    assert len(released) == 7 and all(e.released and e.event == "CPI m/m" and e.currency == "USD" for e in released)
    assert len(upcoming) == 7 and upcoming[0].time > NOW
    assert len(errors) == 1 and "2026-11-10" in errors[0]  # one bad day does not lose the window
    assert len(events_within(upcoming, NOW, 24)) == 1

    # second call: old days come from the cache, recent and future days are still fresh (1h TTL)
    provider.calls.clear()
    svc.window(NOW)
    assert provider.calls == [date(2026, 11, 10)]  # only the day that failed is retried

    # offline: nothing is fetched, cached days are replayed, missing days are skipped quietly
    provider.calls.clear()
    offline = CalendarService(provider, DataCache(log, offline=True), ["USD"])
    released2, _, errors2 = offline.window(NOW)
    assert provider.calls == [] and errors2 == [] and len(released2) == 7


def test_nasdaq_provider_uses_injected_http():
    import json

    seen = []
    cal = NasdaqCalendar(get=lambda url: seen.append(url) or json.dumps(NASDAQ).encode())
    assert len(cal.fetch_day(date(2026, 11, 13))) == 4
    assert seen == ["https://api.nasdaq.com/api/calendar/economicevents?date=2026-11-13"]


RSS = b"""<?xml version="1.0"?><rss version="2.0"><channel><title>Fed</title>
<item><title>Fed holds &amp; signals patience</title><link>https://example.org/a</link>
<description>&lt;p&gt;The Committee &lt;b&gt;decided&lt;/b&gt; to hold.&lt;/p&gt;</description>
<pubDate>Fri, 13 Nov 2026 12:00:00 GMT</pubDate></item>
<item><title>Old speech</title><pubDate>Mon, 02 Nov 2026 12:00:00 GMT</pubDate></item>
<item><title></title></item></channel></rss>"""

ATOM = b"""<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom">
<entry><title>ECB publishes account</title><link href="https://example.org/b"/>
<summary>Account of the meeting</summary><updated>2026-11-13T09:00:00Z</updated></entry></feed>"""


def test_parse_rss_and_atom():
    items = parse_feed(RSS, "Fed")
    assert [i.title for i in items] == ["Fed holds & signals patience", "Old speech"]
    assert items[0].summary == "The Committee decided to hold." and items[0].url == "https://example.org/a"
    assert items[0].published == datetime(2026, 11, 13, 12, 0, tzinfo=timezone.utc)
    atom = parse_feed(ATOM, "ECB")[0]
    assert atom.url == "https://example.org/b" and atom.published.hour == 9


def test_feed_with_doctype_is_refused():
    with pytest.raises(ValueError):
        parse_feed(b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "b">]><rss/>', "bad")


def test_news_service_recent_dedupes_filters_and_survives_a_dead_feed():
    pages = {"https://fed": RSS, "https://fed2": RSS, "https://ecb": ATOM}

    def get(url):
        if url == "https://dead":
            raise ConnectionError("down")
        return pages[url]

    log = EventLog(":memory:")
    feeds = {"Fed": "https://fed", "Fed copy": "https://fed2", "ECB": "https://ecb", "Dead": "https://dead"}
    svc = NewsService(feeds, DataCache(log, now=lambda: NOW), get)
    items, errors = svc.recent(NOW, lookback_hours=48)
    assert [i.title for i in items] == ["Fed holds & signals patience", "ECB publishes account"]  # newest first
    assert len(errors) == 1 and errors[0].startswith("Dead")
    assert log.cache_get("news:Fed") is not None


def test_cache_ttl_offline_and_stale_fallback():
    log = EventLog(":memory:")
    clock = [NOW]
    cache = DataCache(log, now=lambda: clock[0])
    calls = []

    def fetch():
        calls.append(1)
        return {"n": len(calls)}

    assert cache.get("k", fetch, ttl=timedelta(hours=1)) == {"n": 1}
    assert cache.get("k", fetch, ttl=timedelta(hours=1)) == {"n": 1}      # fresh: no refetch
    assert cache.get("k", fetch, ttl=None) == {"n": 1}                    # never expires
    clock[0] += timedelta(hours=2)
    assert cache.get("k", fetch, ttl=timedelta(hours=1)) == {"n": 2}      # expired: refetched

    def broken():
        raise ConnectionError("down")

    clock[0] += timedelta(hours=2)
    assert cache.get("k", broken, ttl=timedelta(hours=1), stale_ok=True) == {"n": 2}
    assert log.recent_events(type="data_stale")
    with pytest.raises(ConnectionError):
        cache.get("k", broken, ttl=timedelta(hours=1))

    offline = DataCache(log, offline=True)
    assert offline.get("k", broken) == {"n": 2}
    with pytest.raises(OfflineMiss):
        offline.get("never", fetch)
    assert len(calls) == 2
