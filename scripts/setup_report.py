"""Performance per playbook setup. Free: reads the SQLite event log, no network, no LLM calls.

Usage (from the project folder, with .venv active):
    python scripts/setup_report.py              the real book (data/desk.db)
    python scripts/setup_report.py --dry-run    the dry run database
    python scripts/setup_report.py --db path/to/other.db
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from agent_desk.attribution import render  # noqa: E402
from agent_desk.config import load_settings  # noqa: E402
from agent_desk.storage import EventLog  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Per setup performance report.")
    parser.add_argument("--dry-run", action="store_true", help="read the dry run database instead of the real one")
    parser.add_argument("--db", type=Path, help="path to a specific database file")
    args = parser.parse_args(argv)

    if hasattr(sys.stdout, "reconfigure"):  # Windows consoles default to a codepage without →
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    settings = load_settings()
    path = args.db or (settings.dry_run_db_file if args.dry_run else settings.db_file)
    if not path.exists():
        print(f"No database at {path}. Run a cycle first: python -m agent_desk.run --once --dry-run")
        return 1
    log = EventLog(path)
    try:
        print(render(log.closed_trades(), log.technical_views(), settings.account.currency))
    finally:
        log.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
