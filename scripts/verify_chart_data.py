"""Check the chart's candles against TradingView and against themselves. Read only: it only fetches candles.

Usage (from the project folder, with .venv active):
    python scripts/verify_chart_data.py                 bid candles, as TradingView's OANDA charts plot
    python scripts/verify_chart_data.py --price M       mid (or A for ask)

For EUR_USD, GBP_USD and USD_JPY it prints the last 5 daily, 4 hour and 1 hour candles in UK time,
then checks that every 4 hour candle equals the 1 hour candles inside it and every daily candle equals
its 4 hour candles. Exit code 1 if anything does not match.
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from agent_desk.analysis import verify  # noqa: E402
from agent_desk.analysis.chartdata import PRICES  # noqa: E402
from agent_desk.config import load_settings  # noqa: E402
from agent_desk.market import ALIGNMENT_TIMEZONE, DAILY_ALIGNMENT, OandaFeed  # noqa: E402

PAIRS = ["EUR_USD", "GBP_USD", "USD_JPY"]
COUNTS = {"D": 40, "H4": 260, "H1": 1100}  # enough 1 hour candles to cover every 4 hour candle checked
NAMES = {"D": "Daily", "H4": "4 hour", "H1": "1 hour"}


def run(feed, price: str = "B", pairs: list[str] = PAIRS, out=print) -> int:
    """Print the candles and the consistency report. Returns the number of mismatches."""
    out(f"OANDA practice candles, {PRICES[price]} prices, times in UK time (Europe/London).")
    out(f"Daily candles are cut at {DAILY_ALIGNMENT}:00 {ALIGNMENT_TIMEZONE}; 4 hour candles are aligned to the same boundary.")
    problems, checked_total = [], 0
    for pair in pairs:
        candles = {tf: feed.get_candles(pair, tf, n, price=price) for tf, n in COUNTS.items()}
        out("")
        out("=" * 86)
        out(f"{pair}  ({PRICES[price]})")
        out("=" * 86)
        for tf in ("D", "H4", "H1"):
            out(f"{NAMES[tf]} candles, last 5 (oldest first):")
            out(f"  {'Opened (UK)':<24}{'Trading day':<14}{'Open':>10}{'High':>10}{'Low':>10}{'Close':>10}")
            for r in verify.rows(pair, tf, candles[tf]):
                note = "" if r["complete"] else "   still forming"
                out(f"  {r['opened_uk']:<24}{r['trading_day']:<14}{r['open']:>10}{r['high']:>10}{r['low']:>10}{r['close']:>10}{note}")
        for big, small in (("H4", "H1"), ("D", "H4")):
            checked, found = verify.check_aggregation(pair, big, candles[big], small, candles[small])
            checked_total += checked
            problems += found
            out(f"Consistency: {checked} {NAMES[big].lower()} candles rebuilt from their {NAMES[small].lower()} candles: "
                + ("all match." if not found else f"{len(found)} MISMATCH(ES)."))
    out("")
    if problems:
        out(f"MISMATCHES ({len(problems)}):")
        for p in problems:
            out(f"  {p}")
    else:
        out(f"All {checked_total} candles checked are consistent across timeframes.")
    return len(problems)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Print recent candles and check them across timeframes.")
    parser.add_argument("--price", choices=list(PRICES), default="B", help="B bid (default), M mid, A ask")
    args = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    secrets = load_settings().secrets
    if not secrets.oanda_api_token or not secrets.oanda_account_id:
        print("OANDA_API_TOKEN or OANDA_ACCOUNT_ID is empty in .env. Run scripts/check_connections.py.")
        return 2
    feed = OandaFeed(secrets.oanda_api_token, secrets.oanda_account_id, secrets.oanda_env)
    return 1 if run(feed, args.price) else 0


if __name__ == "__main__":
    sys.exit(main())
