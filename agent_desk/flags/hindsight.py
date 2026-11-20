"""What happened next, and what Euan makes of it: the review pass over his own calls.

The eye test said his takes did not beat his rejects. This is the page behind that number: each
chart he judged, the trade it would have been, and the ten 4 hour candles that followed, so he
can see which ones failed and why. His second opinion is recorded, because the useful question
is not whether the calls were wrong but *how*: a bad read of the chart, or context the blind
charts had taken away from him.

Those verdicts are evidence about the experiment, not about the market. Nothing here feeds back
into the detector's thresholds.
"""

from __future__ import annotations

import csv
import os
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from agent_desk.backtest.data import Bar
from agent_desk.backtest.eye_test import Done, trade_detail
from agent_desk.config import Settings
from agent_desk.flags.candidates import LABELS_DIR
from agent_desk.flags.tune import Item
from agent_desk.schemas import Candle

NOTES_FILE = LABELS_DIR / "review_notes.csv"
FORWARD_BARS = 10
FIELDS = ["candidate_id", "pair", "answer", "r_multiple", "reason", "verdict", "note", "reviewed_at"]

VERDICTS = {
    "still right": "I would take it again; it just did not work",
    "bad read": "I misread the chart, I can see it now",
    "missing context": "I needed the daily, the trend or the news to call this",
    "stop too tight": "the call was fine, the stop was in the wrong place",
}


@dataclass(frozen=True)
class Review:
    """One judged chart with its outcome and the bars that followed."""

    item: Item
    done: Done
    forward: tuple[Candle, ...]

    @property
    def id(self) -> str:
        return self.item.id

    @property
    def won(self) -> bool:
        return self.done.r_multiple > 0


def build(items: list[Item], h4: dict[str, list[Bar]], h1: dict[str, list[Bar]], settings: Settings,
          target_r: float = 3.0, stop_atr: float = 0.5, forward: int = FORWARD_BARS) -> list[Review]:
    """Every item that can be traded, with the next `forward` 4 hour candles attached."""
    h4_times = {p: [b.time for b in bars] for p, bars in h4.items()}
    h1_times = {p: [b.time for b in bars] for p, bars in h1.items()}
    out: list[Review] = []
    for item in items:
        if item.pair not in h4:
            continue
        done = trade_detail(item, h4[item.pair], h1[item.pair], h4_times[item.pair], h1_times[item.pair],
                            settings, target_r, stop_atr)
        if done is None:
            continue
        after = h4[item.pair][done.bar_index: done.bar_index + forward]
        out.append(Review(item=item, done=done, forward=tuple(b.mid for b in after)))
    out.sort(key=lambda r: r.done.r_multiple)  # worst first: the failures are the point
    return out


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


class NoteStore:
    """Euan's second opinion on each chart, written the moment it is given."""

    def __init__(self, path: Path = NOTES_FILE):
        self.path = path

    def read(self) -> dict[str, dict[str, str]]:
        if not self.path.exists():
            return {}
        with self.path.open(newline="", encoding="utf-8") as fh:
            return {r["candidate_id"]: r for r in csv.DictReader(fh) if r.get("candidate_id")}

    def save(self, review: Review, verdict: str, note: str = "") -> None:
        if verdict not in VERDICTS:
            raise ValueError(f"unknown verdict {verdict!r}")
        rows = self.read()
        rows[review.id] = {
            "candidate_id": review.id, "pair": review.item.pair, "answer": review.item.answer,
            "r_multiple": f"{review.done.r_multiple:.3f}", "reason": review.done.reason,
            "verdict": verdict, "note": note, "reviewed_at": _now(),
        }
        self._write(list(rows.values()))

    def _write(self, rows: list[dict[str, str]]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".csv.tmp")
        with tmp.open("w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=FIELDS)
            writer.writeheader()
            for row in rows:
                writer.writerow({k: row.get(k, "") for k in FIELDS})
        os.replace(tmp, self.path)

    def resume_at(self, order: list[str]) -> int:
        done = self.read()
        for i, cid in enumerate(order):
            if cid not in done:
                return i
        return len(order)

    def tally(self) -> dict[str, int]:
        counts = {v: 0 for v in VERDICTS}
        for row in self.read().values():
            if row.get("verdict") in counts:
                counts[row["verdict"]] += 1
        return counts
