"""Headlines from free RSS/Atom feeds: central bank press releases plus one FX newswire.

Feed text is untrusted input. It is parsed with DOCTYPE/entity declarations
refused, stripped of markup, truncated, and only ever handed to an agent as
data inside its context.
"""

from __future__ import annotations

import html
import re
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime

from agent_desk.data.cache import DataCache, HttpGet, OfflineMiss, http_get
from agent_desk.schemas import NewsItem

_TAG = re.compile(r"<[^>]+>")
_WS = re.compile(r"\s+")
MAX_FEED_BYTES = 5_000_000


def _text(raw: str | None, limit: int) -> str:
    if not raw:
        return ""
    return _WS.sub(" ", html.unescape(_TAG.sub(" ", html.unescape(raw)))).strip()[:limit]


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower()


def _parse_date(raw: str | None) -> datetime | None:
    if not raw:
        return None
    raw = raw.strip()
    try:
        dt = parsedate_to_datetime(raw)  # RSS: RFC 822
    except (TypeError, ValueError):
        try:
            dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))  # Atom / Dublin Core
        except ValueError:
            return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def parse_feed(content: bytes, source: str) -> list[NewsItem]:
    """Parse RSS 2.0, RSS 1.0 (RDF) or Atom into NewsItems."""
    if len(content) > MAX_FEED_BYTES:
        raise ValueError("feed too large")
    head = content[:4096].lower()
    if b"<!doctype" in head or b"<!entity" in head:
        raise ValueError("feed declares a DOCTYPE or entities; refusing to parse it")
    root = ET.fromstring(content)
    items = []
    for node in root.iter():
        if _local(node.tag) not in ("item", "entry"):
            continue
        fields: dict[str, str] = {}
        for child in node:
            name = _local(child.tag)
            if name == "link" and not (child.text or "").strip():
                fields.setdefault("link", child.attrib.get("href", ""))
            else:
                fields.setdefault(name, child.text or "")
        title = _text(fields.get("title"), 200)
        if not title:
            continue
        items.append(
            NewsItem(
                source=source,
                title=title,
                summary=_text(fields.get("description") or fields.get("summary") or fields.get("content"), 300),
                url=(fields.get("link") or "").strip()[:500],
                published=_parse_date(
                    fields.get("pubdate") or fields.get("published") or fields.get("updated") or fields.get("date")
                ),
            )
        )
    return items


class NewsService:
    def __init__(self, feeds: dict[str, str], cache: DataCache, get: HttpGet = http_get):
        self.feeds = feeds
        self.cache = cache
        self._get = get

    def _feed(self, source: str, url: str) -> list[NewsItem]:
        raw = self.cache.get(
            f"news:{source}",
            lambda: [i.model_dump(mode="json") for i in parse_feed(self._get(url), source)],
            ttl=timedelta(minutes=30),
            stale_ok=True,
        )
        return [NewsItem.model_validate(i) for i in raw]

    def recent(self, now: datetime, lookback_hours: int = 48, max_items: int = 40) -> tuple[list[NewsItem], list[str]]:
        """(items newest first, errors). One dead feed never blocks the others."""
        items: list[NewsItem] = []
        errors: list[str] = []
        for source, url in self.feeds.items():
            try:
                items.extend(self._feed(source, url))
            except OfflineMiss:
                continue
            except Exception as exc:
                errors.append(f"{source}: {type(exc).__name__}: {exc}")
        cutoff = now - timedelta(hours=lookback_hours)
        seen: set[str] = set()
        fresh = []
        for item in items:
            key = item.title.lower()
            if key in seen or (item.published is not None and not cutoff <= item.published <= now + timedelta(hours=1)):
                continue
            seen.add(key)
            fresh.append(item)
        fresh.sort(key=lambda i: i.published or cutoff, reverse=True)
        return fresh[:max_items], errors


def news_row(item: NewsItem) -> dict:
    row = {"source": item.source, "title": item.title}
    if item.published:
        row["when"] = item.published.strftime("%a %d %b %H:%M UTC")
    if item.summary and item.summary.lower() != item.title.lower():
        row["summary"] = item.summary
    return row
