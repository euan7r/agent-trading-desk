"""Ten years of OANDA practice candles, bid and ask, stored locally through the cache layer.

Each (pair, granularity, period) chunk is one cache entry in `data/history.db` (gitignored).
Finished periods never expire, so a download can be stopped and resumed and only the
current period is fetched again. Requests stay under OANDA's 5000 candle limit by chunking
H1 by month and H4 and D by year.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from agent_desk.config import PROJECT_ROOT
from agent_desk.data.cache import DataCache, OfflineMiss
from agent_desk.market import ALIGNMENT_TIMEZONE, DAILY_ALIGNMENT, OandaFeed, parse_time
from agent_desk.schemas import Candle
from agent_desk.storage import EventLog

HISTORY_DB = PROJECT_ROOT / "data" / "history.db"
PAIRS = ["EUR_USD", "GBP_USD", "USD_JPY"]
CONVERSION_PAIRS = ["GBP_JPY"]  # to convert USD_JPY P&L into GBP; GBP_USD is already in the universe
GRANULARITIES = {"D": "year", "H4": "year", "H1": "month"}
DEFAULT_START = date(2014, 1, 1)


@dataclass(frozen=True)
class Bar:
    """One candle with both sides of the market. Prices are (open, high, low, close)."""

    time: datetime
    bid: tuple[float, float, float, float]
    ask: tuple[float, float, float, float]
    complete: bool = True

    @property
    def mid(self) -> Candle:
        return Candle(time=self.time, open=(self.bid[0] + self.ask[0]) / 2, high=(self.bid[1] + self.ask[1]) / 2,
                      low=(self.bid[2] + self.ask[2]) / 2, close=(self.bid[3] + self.ask[3]) / 2, complete=self.complete)

    def side(self, which: str) -> Candle:
        o, h, l, c = self.bid if which == "bid" else self.ask
        return Candle(time=self.time, open=o, high=h, low=l, close=c, complete=self.complete)

    @property
    def spread(self) -> float:
        return self.ask[3] - self.bid[3]


def parse_bars(data: dict[str, Any]) -> list[Bar]:
    out = []
    for c in data.get("candles", []):
        b, a = c["bid"], c["ask"]
        out.append(Bar(parse_time(c["time"]), (float(b["o"]), float(b["h"]), float(b["l"]), float(b["c"])),
                       (float(a["o"]), float(a["h"]), float(a["l"]), float(a["c"])), bool(c.get("complete", True))))
    return out


def to_rows(bars: list[Bar]) -> list[list[Any]]:
    return [[b.time.isoformat(), list(b.bid), list(b.ask), b.complete] for b in bars]


def from_rows(rows: list[list[Any]]) -> list[Bar]:
    return [Bar(datetime.fromisoformat(t), tuple(b), tuple(a), bool(c)) for t, b, a, c in rows]


def periods(start: date, end: date, unit: str) -> list[tuple[date, date]]:
    """[start, end) split by calendar year or month, so every chunk stays under 5000 candles."""
    out, cur = [], start
    while cur < end:
        if unit == "year":
            nxt = date(cur.year + 1, 1, 1)
        else:
            nxt = date(cur.year + (cur.month == 12), cur.month % 12 + 1, 1)
        out.append((cur, min(nxt, end)))
        cur = nxt
    return out


def fetch_range(feed: OandaFeed, instrument: str, granularity: str, start: date, end: date) -> list[Bar]:
    """Bid and ask candles from `start` up to (not including) `end`, paginating if OANDA cuts a reply at 5000."""
    bars: list[Bar] = []
    frm = datetime(start.year, start.month, start.day, tzinfo=timezone.utc)
    to = min(datetime(end.year, end.month, end.day, tzinfo=timezone.utc),
             datetime.now(timezone.utc).replace(microsecond=0))  # OANDA refuses a `to` in the future
    while frm < to:
        params = {
            "granularity": granularity, "price": "BA", "from": frm.isoformat().replace("+00:00", "Z"),
            "to": to.isoformat().replace("+00:00", "Z"), "dailyAlignment": DAILY_ALIGNMENT,
            "alignmentTimezone": ALIGNMENT_TIMEZONE, "includeFirst": "true",
        }
        for attempt in range(6):  # OANDA practice answers an occasional 401 or 5xx that a retry clears
            try:
                data = feed._get(f"/v3/instruments/{instrument}/candles", params)
                break
            except Exception:
                if attempt == 5:
                    raise
                time.sleep(1.5 * (attempt + 1))
        chunk = [b for b in parse_bars(data) if b.time < to]
        bars += [b for b in chunk if not bars or b.time > bars[-1].time]
        if len(data.get("candles", [])) < 5000 or not chunk:
            break
        frm = chunk[-1].time + timedelta(seconds=1)
    return bars


class History:
    """Local candle history: every chunk goes through the cache layer; nothing is fetched twice."""

    def __init__(self, cache: DataCache, feed: OandaFeed | None = None, today: date | None = None):
        self.cache, self.feed = cache, feed
        self.today = today or datetime.now(timezone.utc).date()

    @classmethod
    def open(cls, feed: OandaFeed | None = None, path: Path = HISTORY_DB, offline: bool | None = None) -> History:
        log = EventLog(path)
        return cls(DataCache(log, offline=feed is None if offline is None else offline), feed)

    def _key(self, instrument: str, granularity: str, start: date) -> str:
        return f"history:{instrument}:{granularity}:{start.isoformat()}"

    def chunk(self, instrument: str, granularity: str, start: date, end: date) -> list[Bar]:
        finished = end <= self.today  # a period that is over never changes, so it is cached for good
        rows = self.cache.get(
            self._key(instrument, granularity, start),
            lambda: to_rows(fetch_range(self.feed, instrument, granularity, start, end)),
            ttl=None if finished else timedelta(hours=1),
        )
        return from_rows(rows)

    def bars(self, instrument: str, granularity: str, start: date = DEFAULT_START, end: date | None = None,
             progress: Callable[[str], None] | None = None) -> list[Bar]:
        """Completed bars from `start` to `end` (default: today), oldest first."""
        end = end or self.today + timedelta(days=1)
        out: list[Bar] = []
        for a, b in periods(start, end, GRANULARITIES[granularity]):
            try:
                chunk = self.chunk(instrument, granularity, a, b)
            except OfflineMiss:
                raise OfflineMiss(f"{instrument} {granularity} from {a} is not downloaded; run: "
                                  "python -m agent_desk.backtest download") from None
            out += [x for x in chunk if x.complete and (not out or x.time > out[-1].time)]
            if progress:
                progress(f"{instrument} {granularity} {a:%Y-%m}: {len(chunk)} bars")
        return out

    def download(self, pairs: list[str] | None = None, start: date = DEFAULT_START,
                 progress: Callable[[str], None] = print) -> dict[str, int]:
        counts = {}
        for pair in pairs or PAIRS + CONVERSION_PAIRS:
            for gran in GRANULARITIES:
                counts[f"{pair} {gran}"] = len(self.bars(pair, gran, start, progress=progress))
        return counts
