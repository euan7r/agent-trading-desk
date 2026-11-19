"""Where Euan says the level is: one anchored point per chart, not a free floating price.

Phase 1 established that his answer turns on whether the pole broke a level that mattered, and
that the detector cannot tell his levels from the dozens of other pivots in the window. This is
how he tells it: he clicks the candle that makes the level, so every pick carries a bar as well
as a price, and the features that might explain it — age, prior reactions, whether it is the
window's extreme — become computable.

Still no trade outcome anywhere.
"""

from __future__ import annotations

import csv
import os
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from agent_desk.flags.candidates import LABELS_DIR

PICKS_FILE = LABELS_DIR / "level_picks.csv"
ANCHORS = ("high", "close", "low")
ANCHOR_INDEX = {"open": 0, "high": 1, "low": 2, "close": 3}
MAX_LEVELS = 2


@dataclass(frozen=True)
class Pick:
    """One level: the bar that makes it, which part of that bar, and where price reacted to it."""

    candidate_id: str
    pair: str
    direction: str
    trigger_time: str
    level_no: int
    bar_index: int
    anchor: str
    price: float
    reactions: tuple[int, ...] = ()
    note: str = ""
    picked_at: str = ""

    def row(self) -> dict[str, str]:
        return {
            "candidate_id": self.candidate_id, "pair": self.pair, "direction": self.direction,
            "trigger_time": self.trigger_time, "level_no": str(self.level_no),
            "bar_index": str(self.bar_index), "anchor": self.anchor, "price": f"{self.price:.6f}",
            "reactions": " ".join(str(r) for r in self.reactions), "note": self.note,
            "picked_at": self.picked_at or _now(),
        }


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


FIELDS = list(Pick("", "", "", "", 0, 0, "", 0.0).row())


def price_at(window: list[list[float]], bar_index: int, anchor: str) -> float:
    """The real price the pick means, from the candle it was anchored to."""
    if anchor not in ANCHOR_INDEX:
        raise ValueError(f"unknown anchor {anchor!r}")
    if not 0 <= bar_index < len(window):
        raise IndexError(f"bar {bar_index} is not in a window of {len(window)}")
    return window[bar_index][ANCHOR_INDEX[anchor]]


def default_anchor(direction: str) -> str:
    """A bull flag breaks resistance overhead, a bear flag support beneath."""
    return "high" if direction == "bull" else "low"


class PickStore:
    """The level picks file. Every save rewrites it, so a correction replaces rather than piles up."""

    def __init__(self, path: Path = PICKS_FILE):
        self.path = path

    def read(self) -> list[dict[str, str]]:
        if not self.path.exists():
            return []
        with self.path.open(newline="", encoding="utf-8") as fh:
            return [r for r in csv.DictReader(fh) if r.get("candidate_id")]

    def by_candidate(self) -> dict[str, list[dict[str, str]]]:
        out: dict[str, list[dict[str, str]]] = {}
        for row in self.read():
            out.setdefault(row["candidate_id"], []).append(row)
        for rows in out.values():
            rows.sort(key=lambda r: int(r["level_no"]))
        return out

    def save(self, picks: list[Pick], candidate_id: str) -> None:
        """Replace every pick for one chart with these. An empty list records that it was skipped."""
        rows = [r for r in self.read() if r["candidate_id"] != candidate_id]
        rows += [p.row() for p in picks]
        self._write(rows)

    def _write(self, rows: list[dict[str, str]]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".csv.tmp")
        with tmp.open("w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=FIELDS)
            writer.writeheader()
            for row in rows:
                writer.writerow({k: row.get(k, "") for k in FIELDS})
        os.replace(tmp, self.path)

    def skip(self, candidate_id: str) -> None:
        """Nothing to point at here: remember that it was looked at, so it is not offered again."""
        rows = [r for r in self.read() if r["candidate_id"] != candidate_id]
        rows.append({k: "" for k in FIELDS} | {"candidate_id": candidate_id, "level_no": "0",
                                               "bar_index": "-1", "picked_at": _now()})
        self._write(rows)

    def done(self) -> set[str]:
        return {r["candidate_id"] for r in self.read()}

    def resume_at(self, order: list[str]) -> int:
        done = self.done()
        for i, candidate_id in enumerate(order):
            if candidate_id not in done:
                return i
        return len(order)


def queue(candidates: list[dict], answers: dict[str, dict[str, str]], tick: str = "broke_level",
          directions: tuple[str, ...] = ("bull",)) -> list[dict]:
    """The charts to point at: the ones he said a level was broken on, in batch order."""
    return [c for c in candidates
            if c["direction"] in directions and answers.get(c["id"], {}).get(tick) == "true"]
