"""Euan's answers on the flag candidates: read, written and resumed from one CSV.

Every answer is written the moment it is given, so closing the page never loses one, and
re-answering a candidate replaces its row rather than adding a second. The file is
committed: it is the ground truth the detector will be tuned against.
"""

from __future__ import annotations

import csv
import os
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from agent_desk.config import PROJECT_ROOT

UK = ZoneInfo("Europe/London")
LABELS_DIR = PROJECT_ROOT / "data" / "labels"
LABELS_FILE = LABELS_DIR / "flag_labels.csv"
ADDED_FILE = LABELS_DIR / "added_flags.csv"

ANSWERS = ["take", "reject", "unsure"]
FIELDS = ["candidate_id", "pair", "direction", "trigger_time", "answer",
          "broke_level", "retest", "pin_at_end", "note", "labelled_at"]
ADDED_FIELDS = ["pair", "direction", "trigger_uk", "trigger_utc", "note", "added_at"]
TICKS = ["broke_level", "retest", "pin_at_end"]


@dataclass(frozen=True)
class Label:
    candidate_id: str
    pair: str
    direction: str
    trigger_time: str
    answer: str
    broke_level: bool = False
    retest: bool = False
    pin_at_end: bool = False
    note: str = ""
    labelled_at: str = ""

    def row(self) -> dict[str, str]:
        return {
            "candidate_id": self.candidate_id, "pair": self.pair, "direction": self.direction,
            "trigger_time": self.trigger_time, "answer": self.answer,
            "broke_level": str(bool(self.broke_level)).lower(), "retest": str(bool(self.retest)).lower(),
            "pin_at_end": str(bool(self.pin_at_end)).lower(), "note": self.note,
            "labelled_at": self.labelled_at or _now(),
        }


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def parse_uk_time(text: str) -> datetime:
    """A UK local time typed by hand ("2017-03-14 13:00") as an aware UTC datetime."""
    stamp = datetime.fromisoformat(text.strip().replace("/", "-"))
    if stamp.tzinfo is not None:
        return stamp.astimezone(timezone.utc)
    return stamp.replace(tzinfo=UK).astimezone(timezone.utc)


class LabelStore:
    """The answers file. Reads are cheap; every write rewrites the whole file atomically."""

    def __init__(self, path: Path = LABELS_FILE, added_path: Path = ADDED_FILE):
        self.path = path
        self.added_path = added_path

    def read(self) -> dict[str, dict[str, str]]:
        """Every answer so far, by candidate id, in the order they were written."""
        if not self.path.exists():
            return {}
        with self.path.open(newline="", encoding="utf-8") as fh:
            return {r["candidate_id"]: r for r in csv.DictReader(fh) if r.get("candidate_id")}

    def save(self, label: Label) -> None:
        """Add or replace one answer, on disk, now."""
        rows = self.read()
        rows[label.candidate_id] = label.row()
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
        """Where to pick up: the first candidate in `order` with no answer, else the end."""
        done = self.read()
        for i, candidate_id in enumerate(order):
            if candidate_id not in done:
                return i
        return len(order)

    def counts(self) -> dict[str, int]:
        out = {a: 0 for a in ANSWERS}
        for row in self.read().values():
            answer = row.get("answer", "")
            if answer in out:
                out[answer] += 1
        return out

    # ---------------------------------------------------------------- flags the finder missed

    def add_missed(self, pair: str, direction: str, trigger_uk: str, note: str = "") -> dict[str, str]:
        """A flag Euan spotted that the loose finder never offered him."""
        utc = parse_uk_time(trigger_uk)
        row = {"pair": pair, "direction": direction, "trigger_uk": trigger_uk.strip(),
               "trigger_utc": utc.isoformat(), "note": note, "added_at": _now()}
        self.added_path.parent.mkdir(parents=True, exist_ok=True)
        new = not self.added_path.exists()
        with self.added_path.open("a", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=ADDED_FIELDS)
            if new:
                writer.writeheader()
            writer.writerow(row)
        return row

    def added(self) -> list[dict[str, str]]:
        if not self.added_path.exists():
            return []
        with self.added_path.open(newline="", encoding="utf-8") as fh:
            return list(csv.DictReader(fh))


# ---------------------------------------------------------------- what to put in front of him

NEW, REVIEW = "new", "review"
MODES = (NEW, REVIEW)


def queue(candidates: list[dict], answered: set[str], mode: str = NEW,
          directions: tuple[str, ...] = ("bull",)) -> list[dict]:
    """The candidates to walk through, in batch order.

    `new` keeps every candidate of the chosen directions, answered ones included, so Back
    still reaches them; `review` keeps only the answered ones, which is the pass for going
    back over charts to tick the boxes without hunting for them.
    """
    if mode not in MODES:
        raise ValueError(f"unknown mode {mode!r}")
    rows = [c for c in candidates if c["direction"] in directions]
    return [c for c in rows if c["id"] in answered] if mode == REVIEW else rows
