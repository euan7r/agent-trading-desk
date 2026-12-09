"""CLI: python -m agent_desk.backtest download | run [--use-holdout]"""

from __future__ import annotations

import argparse
import sys
from datetime import date

from agent_desk.backtest.data import DEFAULT_START, History
from agent_desk.config import load_settings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m agent_desk.backtest")
    sub = parser.add_subparsers(dest="command", required=True)
    dl = sub.add_parser("download", help="fetch OANDA practice candles into data/history.db (resumable)")
    dl.add_argument("--start", type=date.fromisoformat, default=DEFAULT_START)
    dl.add_argument("--pairs", help="comma separated, default: the universe plus conversion pairs")
    run = sub.add_parser("run", help="evaluate the playbook rules and write reports/backtest_stage_a.md")
    run.add_argument("--use-holdout", action="store_true", help="also run the sealed 2024+ period (logged)")
    run.add_argument("--grids", action="store_true", help="also run the sensitivity grids and Monte Carlo")
    run.add_argument("--start", type=date.fromisoformat, default=DEFAULT_START)
    pin = sub.add_parser("pin", help="the simple pin bar study (v2): writes reports/backtest_pin_v2.md")
    pin.add_argument("--start", type=date.fromisoformat, default=DEFAULT_START)
    pin.add_argument("--bootstrap", type=int, default=10_000, help="bootstrap resamples per result")
    ses = sub.add_parser("session", help="the New York session flag: writes reports/backtest_session_flag.md")
    ses.add_argument("--start", type=date.fromisoformat, default=DEFAULT_START)
    ses.add_argument("--bootstrap", type=int, default=10_000, help="bootstrap resamples per result")
    ses.add_argument("--hourly", action="store_true", help="read signals and enter on hourly bars")
    ses.add_argument("--rebuild", action="store_true",
                     help="rewrite the report from the saved backtests, without running them again")
    rec = sub.add_parser("reclaim", help="the break and reclaim setup: writes reports/backtest_reclaim.md")
    rec.add_argument("--start", type=date.fromisoformat, default=DEFAULT_START)
    rec.add_argument("--bootstrap", type=int, default=10_000, help="bootstrap resamples per result")
    flag = sub.add_parser("flag", help="the 4H flag break as calibrated: writes reports/backtest_flag.md")
    flag.add_argument("--start", type=date.fromisoformat, default=DEFAULT_START)
    flag.add_argument("--bootstrap", type=int, default=10_000, help="bootstrap resamples per result")
    args = parser.parse_args(argv)

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    settings = load_settings()

    if args.command == "download":
        from agent_desk.market import OandaFeed

        s = settings.secrets
        if not s.oanda_api_token or not s.oanda_account_id:
            print("OANDA_API_TOKEN or OANDA_ACCOUNT_ID is empty in .env.")
            return 2
        history = History.open(OandaFeed(s.oanda_api_token, s.oanda_account_id, s.oanda_env))
        pairs = [p.strip().upper() for p in args.pairs.split(",")] if args.pairs else None
        counts = history.download(pairs, args.start)
        for name, n in counts.items():
            print(f"{name:<14}{n:>8,} bars")
        return 0

    if args.command == "session":
        from agent_desk.backtest.session_report import run_session_study

        print(run_session_study(settings, History.open(), args.start, bootstrap_runs=args.bootstrap,
                                hourly=args.hourly, rebuild=args.rebuild))
        return 0

    if args.command == "reclaim":
        from agent_desk.backtest.reclaim_report import run_reclaim_study

        print(run_reclaim_study(settings, History.open(), args.start, bootstrap_runs=args.bootstrap))
        return 0

    if args.command == "flag":
        from agent_desk.backtest.flag_report import run_flag_study

        print(run_flag_study(settings, History.open(), args.start, bootstrap_runs=args.bootstrap))
        return 0

    if args.command == "pin":
        from agent_desk.backtest.pin_report import run_pin_study

        print(run_pin_study(settings, History.open(), args.start, bootstrap_runs=args.bootstrap))
        return 0

    from agent_desk.backtest.evaluate import run_stage_a

    report = run_stage_a(settings, History.open(), args.start, use_holdout=args.use_holdout, grids=args.grids)
    print(report)
    return 0


if __name__ == "__main__":
    sys.exit(main())
