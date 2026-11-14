"""Command line entry point.

    python -m agent_desk.run --once              one real cycle (OANDA practice quotes, real LLM calls)
    python -m agent_desk.run --once --dry-run    offline: scripted LLM, cached or sample data, no spend
    python -m agent_desk.run --once --pairs EUR_USD,GBP_USD
"""

from __future__ import annotations

import argparse
import sys
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from agent_desk import alerts
from agent_desk.config import PROJECT_ROOT, Settings, load_settings
from agent_desk.data.cache import DataCache
from agent_desk.data.calendar import CalendarService, NasdaqCalendar
from agent_desk.data.market import CachedFeed
from agent_desk.data.news import NewsService
from agent_desk.orchestrator import Orchestrator
from agent_desk.report import CycleReport, render
from agent_desk.storage import EventLog

PLAYBOOK = PROJECT_ROOT / "config" / "playbook.md"


def next_run(settings: Settings, now: datetime | None = None) -> datetime:
    """The next scheduled cycle time, in the schedule's own timezone."""
    tz = ZoneInfo(settings.schedule.timezone)
    now = (now or datetime.now(tz)).astimezone(tz)
    hour, minute = (int(x) for x in settings.schedule.run_time.split(":"))
    run = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    while run <= now or run.weekday() >= 5:
        run += timedelta(days=1)
    return run


def build(settings: Settings, dry_run: bool) -> tuple[Orchestrator, EventLog]:
    playbook = PLAYBOOK.read_text(encoding="utf-8") if PLAYBOOK.exists() else ""
    if dry_run:
        from agent_desk.llm.demo import DemoLLM

        log = EventLog(settings.dry_run_db_file)
        # Replay data cached by real runs when there is any; never write to the real database.
        source = EventLog(settings.db_file) if settings.db_file.exists() else log
        cache = DataCache(source, offline=True)
        llm, feed, venue, notifier = DemoLLM(), None, None, None
    else:
        from agent_desk.llm import make_client
        from agent_desk.market import OandaFeed

        secrets = settings.secrets
        if not secrets.oanda_api_token or not secrets.oanda_account_id:
            raise SystemExit("OANDA_API_TOKEN or OANDA_ACCOUNT_ID is empty in .env. Run scripts/check_connections.py.")
        log = EventLog(settings.db_file)
        cache = DataCache(log)
        llm = make_client(settings)
        feed = OandaFeed(secrets.oanda_api_token, secrets.oanda_account_id, secrets.oanda_env)
        venue = None
        if settings.execution.mirror_to_oanda:
            from agent_desk.oanda_trading import OandaTrader

            venue = OandaTrader(secrets.oanda_api_token, secrets.oanda_account_id, secrets.oanda_env)  # practice only
        notifier = alerts.make_notifier(secrets.telegram_bot_token, secrets.telegram_chat_id)

    orchestrator = Orchestrator(
        settings,
        llm,
        CachedFeed(feed, cache),
        CalendarService(NasdaqCalendar(), cache, settings.data.currencies),
        NewsService(settings.data.news_feeds, cache),
        log,
        dry_run=dry_run,
        playbook=playbook,
        venue=venue,
        notifier=notifier,
    )
    return orchestrator, log


def run_once(settings: Settings, dry_run: bool, pairs: list[str] | None) -> CycleReport:
    orchestrator, log = build(settings, dry_run)
    try:
        return orchestrator.run_cycle(pairs)
    except Exception as exc:  # the cycle died: say so on the phone, then fail loudly as before
        orchestrator.alert(alerts.cycle_error("cycle", f"{type(exc).__name__}: {exc}"))
        raise
    finally:
        log.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m agent_desk.run", description="Run the FX desk.")
    parser.add_argument("--once", action="store_true", help="run one research → trade cycle and exit")
    parser.add_argument("--dry-run", action="store_true", help="offline: scripted LLM and cached data, no spend")
    parser.add_argument("--pairs", help="comma separated subset of the universe, e.g. EUR_USD,GBP_USD")
    parser.add_argument("--settings", type=Path, help="path to an alternative settings.toml")
    args = parser.parse_args(argv)

    if hasattr(sys.stdout, "reconfigure"):  # Windows consoles default to a codepage without → or ≈
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    settings = load_settings(args.settings) if args.settings else load_settings()
    if not args.once:
        run = next_run(settings)
        print(f"Next scheduled cycle: {run:%a %d %b %Y %H:%M} {settings.schedule.timezone} "
              f"({run.astimezone(ZoneInfo('Europe/London')):%H:%M} UK).")
        print("Run a cycle now with --once (add --dry-run to test offline). To run it every weekday at 13:00 UK, "
              "install the Windows scheduled task: scripts\\install_schedule.ps1")
        return 0

    pairs = [p.strip() for p in args.pairs.split(",") if p.strip()] if args.pairs else None
    report = run_once(settings, args.dry_run, pairs)
    print(render(report))
    return 0


if __name__ == "__main__":
    sys.exit(main())
