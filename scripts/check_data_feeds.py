"""Check the economic calendar and news feeds from your machine. Free: no LLM calls.

Usage (from the project folder, with .venv active):
    python scripts/check_data_feeds.py
"""

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from agent_desk.config import load_settings  # noqa: E402
from agent_desk.data.cache import http_get  # noqa: E402
from agent_desk.data.calendar import NasdaqCalendar  # noqa: E402
from agent_desk.data.news import parse_feed  # noqa: E402

OK, FAIL = "[ OK ]", "[FAIL]"


def main() -> None:
    settings = load_settings()
    wanted = set(settings.data.currencies)
    good = True

    # The most recent weekday always has releases, so an empty answer means the feed is broken.
    day = datetime.now(timezone.utc).date() - timedelta(days=1)
    while day.weekday() >= 5:
        day -= timedelta(days=1)
    try:
        events = NasdaqCalendar().fetch_day(day)
        mine = [e for e in events if e.currency in wanted]
        with_actual = [e for e in mine if e.released]
        if not mine:
            raise RuntimeError(f"feed answered but had no {sorted(wanted)} events for {day}")
        print(f"{OK} Calendar (Nasdaq) {day}: {len(mine)} events, {len(with_actual)} with actuals")
        for e in [x for x in mine if x.high_impact][:5]:
            print(f"       {e.time:%H:%M} {e.currency} {e.event}: actual {e.actual} | consensus {e.consensus}"
                  f" | previous {e.previous}")
    except Exception as exc:
        good = False
        print(f"{FAIL} Calendar (Nasdaq): {type(exc).__name__}: {exc}")

    for source, url in settings.data.news_feeds.items():
        try:
            items = parse_feed(http_get(url), source)
            if not items:
                raise RuntimeError("feed parsed but contained no items")
            print(f"{OK} News {source}: {len(items)} items, latest: {items[0].title[:70]}")
        except Exception as exc:
            good = False
            print(f"{FAIL} News {source}: {type(exc).__name__}: {exc}")

    sys.exit(0 if good else 1)


if __name__ == "__main__":
    main()
