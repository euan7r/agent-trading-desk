"""The candle history store: chunking, parsing, resumable caching. No network."""

from datetime import date, datetime, timedelta, timezone

import pytest

from agent_desk.backtest import data as hist
from agent_desk.data.cache import DataCache, OfflineMiss
from agent_desk.storage import EventLog


def raw(n: int, start: datetime, step: timedelta, complete_last=True):
    out = []
    for i in range(n):
        p = 1.1 + 0.001 * i
        out.append({"time": (start + step * i).isoformat().replace("+00:00", "Z"), "complete": complete_last or i < n - 1,
                    "bid": {"o": f"{p:.5f}", "h": f"{p + 0.002:.5f}", "l": f"{p - 0.001:.5f}", "c": f"{p + 0.0005:.5f}"},
                    "ask": {"o": f"{p + 0.0001:.5f}", "h": f"{p + 0.0021:.5f}", "l": f"{p - 0.0009:.5f}", "c": f"{p + 0.0006:.5f}"}})
    return {"candles": out}


class FakeFeed:
    """Answers candle requests from a scripted series and counts them. Can be made to page at 5000."""

    def __init__(self, bars_per_day: int = 1, page: int = 5000):
        self.calls, self.bars_per_day, self.page = [], bars_per_day, page

    def _get(self, path, params):
        self.calls.append(params)
        frm, to = datetime.fromisoformat(params["from"].replace("Z", "+00:00")), datetime.fromisoformat(params["to"].replace("Z", "+00:00"))
        step = timedelta(days=1) / self.bars_per_day
        n = min(int((to - frm) / step), self.page)
        return raw(n, frm, step)


def test_periods_split_by_year_or_month():
    assert hist.periods(date(2014, 1, 1), date(2016, 6, 1), "year") == [
        (date(2014, 1, 1), date(2015, 1, 1)), (date(2015, 1, 1), date(2016, 1, 1)), (date(2016, 1, 1), date(2016, 6, 1))]
    months = hist.periods(date(2014, 11, 15), date(2015, 2, 1), "month")
    assert months == [(date(2014, 11, 15), date(2014, 12, 1)), (date(2014, 12, 1), date(2015, 1, 1)), (date(2015, 1, 1), date(2015, 2, 1))]
    assert hist.periods(date(2014, 1, 1), date(2014, 1, 1), "year") == []


def test_bars_parse_both_sides_and_round_trip():
    bars = hist.parse_bars(raw(2, datetime(2014, 1, 2, 22, tzinfo=timezone.utc), timedelta(days=1), complete_last=False))
    b = bars[0]
    assert b.bid == (1.1, 1.102, 1.099, 1.1005) and b.ask[0] == pytest.approx(1.1001) and b.complete
    assert not bars[1].complete and b.spread == pytest.approx(0.0001)
    assert b.mid.close == pytest.approx((1.1005 + 1.1006) / 2) and b.side("ask").close == pytest.approx(1.1006)
    assert hist.from_rows(hist.to_rows(bars)) == bars


def test_fetch_range_sets_alignment_and_pages_past_5000():
    feed = FakeFeed(bars_per_day=24, page=5000)
    bars = hist.fetch_range(feed, "EUR_USD", "H1", date(2014, 1, 1), date(2014, 12, 1))  # 334 days = 8016 bars
    assert len(bars) == 8016 and len(feed.calls) == 2
    p = feed.calls[0]
    assert (p["price"], p["dailyAlignment"], p["alignmentTimezone"], p["granularity"]) == ("BA", 17, "America/New_York", "H1")
    assert feed.calls[1]["from"] > feed.calls[0]["from"]
    assert [b.time for b in bars] == sorted({b.time for b in bars})  # no duplicates across the page boundary


def test_history_is_cached_resumable_and_offline_safe(tmp_path):
    log = EventLog(tmp_path / "history.db")
    feed = FakeFeed()
    today = date(2016, 3, 10)
    clock = [datetime(2016, 3, 10, 12, tzinfo=timezone.utc)]
    h = hist.History(DataCache(log, now=lambda: clock[0]), feed, today=today)
    bars = h.bars("EUR_USD", "D", date(2014, 1, 1))
    assert bars[0].time.date() == date(2014, 1, 1) and bars[-1].time.date() == today and len(feed.calls) == 3

    # a second pass an hour later refetches only the unfinished current period
    feed.calls.clear()
    assert len(h.bars("EUR_USD", "D", date(2014, 1, 1))) == len(bars) and feed.calls == []
    clock[0] += timedelta(hours=2)
    again = h.bars("EUR_USD", "D", date(2014, 1, 1))
    assert len(again) == len(bars) and [c["from"][:4] for c in feed.calls] == ["2016"]

    # offline: the finished chunks replay, a missing one says how to get it
    offline = hist.History(DataCache(log, offline=True), None, today=today)
    assert len(offline.bars("EUR_USD", "D", date(2014, 1, 1), date(2016, 1, 1))) == 730
    with pytest.raises(OfflineMiss, match="download"):
        offline.bars("GBP_USD", "D", date(2014, 1, 1))

    counts = h.download(["GBP_USD"], date(2016, 1, 1), progress=lambda s: None)
    assert set(counts) == {"GBP_USD D", "GBP_USD H4", "GBP_USD H1"} and counts["GBP_USD D"] == 70
