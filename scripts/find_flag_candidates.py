"""Find the loose 4H flag candidates and write data/labels/candidates.json.

    python scripts/find_flag_candidates.py            offline, from the downloaded history
    python scripts/find_flag_candidates.py --online   allowed to fetch anything missing

Phase 1 of the flag study: this over-generates on purpose. Label the sample by eye with
`streamlit run dashboard/label_flags.py`.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from agent_desk.backtest.data import History  # noqa: E402
from agent_desk.config import load_settings  # noqa: E402
from agent_desk.flags import candidates as cand  # noqa: E402
from agent_desk.market import OandaFeed  # noqa: E402


def main(argv: list[str]) -> int:
    online = "--online" in argv
    feed = OandaFeed(load_settings()) if online else None
    history = History.open(feed=feed, offline=not online)

    if "--bulls" in argv:
        # Batch two: every bull candidate the first batch did not take, in round robin order
        # over pair and year, so stopping part way through still leaves an even sample.
        already = {c["id"] for c in cand.read()["candidates"]} if cand.CANDIDATES_FILE.exists() else set()
        payload = cand.build(history, size=None, directions=(cand.BULL,), exclude=already, shuffle=False)
        path = cand.write(payload, cand.LABELS_DIR / "candidates_bulls.json")
    else:
        payload = cand.build(history)
        path = cand.write(payload)

    print(f"{payload['found']} loose candidates in {payload['period'][0]} to {payload['period'][1]}, "
          f"{payload['sampled']} sampled")
    by_pair: dict[str, int] = {}
    by_year: dict[int, int] = {}
    by_dir: dict[str, int] = {}
    for c in payload["candidates"]:
        by_pair[c["pair"]] = by_pair.get(c["pair"], 0) + 1
        by_year[c["year"]] = by_year.get(c["year"], 0) + 1
        by_dir[c["direction"]] = by_dir.get(c["direction"], 0) + 1
    print("  by pair:     " + ", ".join(f"{k} {v}" for k, v in sorted(by_pair.items())))
    print("  by year:     " + ", ".join(f"{k} {v}" for k, v in sorted(by_year.items())))
    print("  by direction:" + ", ".join(f" {k} {v}" for k, v in sorted(by_dir.items())))
    print(f"written to {path.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
