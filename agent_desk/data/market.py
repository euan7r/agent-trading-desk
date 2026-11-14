"""Market data through the cache.

Live: every quote and candle request hits OANDA and the result is written to
the cache. Offline (dry run): the cached copy is replayed; anything never
cached falls back to clearly labelled synthetic sample data.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Protocol

from agent_desk.data import sample
from agent_desk.data.cache import DataCache, OfflineMiss
from agent_desk.schemas import Candle, Quote


class MarketData(Protocol):
    def get_quotes(self, instruments: list[str]) -> dict[str, Quote]: ...

    def get_candles(self, instrument: str, granularity: str = "H1", count: int = 100) -> list[Candle]: ...


class CachedFeed:
    def __init__(self, feed: MarketData | None, cache: DataCache):
        if feed is None and not cache.offline:
            raise ValueError("a live run needs a market data feed")
        self.feed = feed
        self.cache = cache
        self.used_sample = False

    def get_quotes(self, instruments: list[str]) -> dict[str, Quote]:
        try:
            raw = self.cache.get(
                "quotes:" + ",".join(sorted(instruments)),
                lambda: {k: q.model_dump(mode="json") for k, q in self.feed.get_quotes(instruments).items()},
                ttl=timedelta(0),
            )
        except OfflineMiss:
            self.used_sample = True
            return sample.quotes(instruments)
        return {k: Quote.model_validate(q) for k, q in raw.items()}

    def get_candles(self, instrument: str, granularity: str = "H1", count: int = 100) -> list[Candle]:
        try:
            raw = self.cache.get(
                f"candles:{instrument}:{granularity}:{count}",
                lambda: [c.model_dump(mode="json") for c in self.feed.get_candles(instrument, granularity, count)],
                ttl=timedelta(0),
            )
        except OfflineMiss:
            self.used_sample = True
            return sample.candles(instrument, granularity, count)
        return [Candle.model_validate(c) for c in raw]
