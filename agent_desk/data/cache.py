"""Write-through cache over the SQLite `data_cache` table.

Every network fetch goes through here. Live runs refresh entries past their
TTL; offline runs (dry runs, tests) only ever read, so they cannot touch the
network or spend money.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from typing import Any

import requests

from agent_desk.storage import EventLog

USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36"

HttpGet = Callable[[str], bytes]


class OfflineMiss(RuntimeError):
    """Offline mode asked for something that was never cached."""


def http_get(url: str, timeout: float = 15.0) -> bytes:
    resp = requests.get(
        url,
        timeout=timeout,
        headers={"User-Agent": USER_AGENT, "Accept": "application/json, application/xml, text/xml, */*"},
    )
    resp.raise_for_status()
    return resp.content


class DataCache:
    def __init__(self, log: EventLog, offline: bool = False, now: Callable[[], datetime] | None = None):
        self.log = log
        self.offline = offline
        self._now = now or (lambda: datetime.now(timezone.utc))

    def get(
        self,
        key: str,
        fetch: Callable[[], Any],
        ttl: timedelta | None = timedelta(0),
        stale_ok: bool = False,
    ) -> Any:
        """Return the cached payload if fresh, else fetch and store it.

        ttl=None never expires; ttl=0 always refetches. With stale_ok, a failed
        fetch falls back to the old copy instead of raising.
        """
        hit = self.log.cache_get(key)
        if self.offline:
            if hit is None:
                raise OfflineMiss(key)
            return hit[0]
        if hit is not None and (ttl is None or timedelta(0) <= self._now() - hit[1] < ttl):
            return hit[0]
        try:
            payload = fetch()
        except Exception:
            if stale_ok and hit is not None:
                self.log.log(type="data_stale", payload={"key": key, "fetched_at": hit[1].isoformat()})
                return hit[0]
            raise
        self.log.cache_put(key, payload, self._now())
        return payload

    def has(self, key: str) -> bool:
        return self.log.cache_get(key) is not None
