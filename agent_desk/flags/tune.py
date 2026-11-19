"""Tune the detector's thresholds to agree with Euan's eye, and measure how well it does.

The rules this phase runs by:

* only Take and Reject answers count; Unsure is excluded, not counted as either;
* the grid is fixed before any score is read, and it is small and declared in the report;
* tuning sees the first 70% of the answers by trigger date and nothing else;
* the last 30% is scored once, at the end, and is never used to choose anything;
* no trade outcome is read, here or anywhere in `agent_desk/flags/`.
"""

from __future__ import annotations

import csv
import json
import math
from dataclasses import dataclass, field
from datetime import datetime
from itertools import product
from pathlib import Path

from agent_desk.flags.candidates import CANDIDATES_FILE, read_all
from agent_desk.flags.detector import Params, as_candles, detect
from agent_desk.flags.labels import LABELS_FILE, TICKS
from agent_desk.schemas import Candle

TRAIN_FRACTION = 0.7
COUNTED = ("take", "reject")


@dataclass(frozen=True)
class Item:
    """One labelled candidate: the window Euan saw, and the answer he gave it."""

    id: str
    pair: str
    direction: str
    trigger_time: datetime
    answer: str
    candles: tuple[Candle, ...]
    batch: str = "candidates"
    ticks: dict[str, bool] = field(default_factory=dict)

    @property
    def wanted(self) -> bool:
        return self.answer == "take"

    @property
    def trigger(self) -> int:
        return len(self.candles) - 1


def load_items(candidates_path: Path | None = None, labels_path: Path = LABELS_FILE) -> list[Item]:
    """Every answered candidate from every batch, oldest trigger first. Unsure answers are left out."""
    payload = (json.loads(candidates_path.read_text(encoding="utf-8")) if candidates_path
               else read_all(CANDIDATES_FILE.parent))
    windows = {c["id"]: c for c in payload["candidates"]}
    with labels_path.open(newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))

    items = []
    for row in rows:
        c = windows.get(row["candidate_id"])
        if c is None or row["answer"] not in COUNTED:
            continue
        when = datetime.fromisoformat(c["trigger_time"])
        items.append(Item(id=c["id"], pair=c["pair"], direction=c["direction"], trigger_time=when,
                          answer=row["answer"], batch=c.get("batch", "candidates"),
                          ticks={k: row.get(k) == "true" for k in TICKS},
                          candles=tuple(as_candles(c["candles"], when))))
    items.sort(key=lambda i: (i.trigger_time, i.id))
    return items


def split(items: list[Item], fraction: float = TRAIN_FRACTION) -> tuple[list[Item], list[Item]]:
    """The first `fraction` of the answers by trigger date, and the rest."""
    cut = int(round(len(items) * fraction))
    return items[:cut], items[cut:]


# ---------------------------------------------------------------- scoring


@dataclass(frozen=True)
class Score:
    """Agreement between the detector and Euan on one set of answers."""

    tp: int = 0  # both say take
    fp: int = 0  # the detector takes, Euan rejects: a false alarm
    fn: int = 0  # Euan takes, the detector misses it
    tn: int = 0  # both reject

    @property
    def total(self) -> int:
        return self.tp + self.fp + self.fn + self.tn

    @property
    def agreement(self) -> float:
        return (self.tp + self.tn) / self.total if self.total else 0.0

    @property
    def precision(self) -> float:
        return self.tp / (self.tp + self.fp) if self.tp + self.fp else 0.0

    @property
    def recall(self) -> float:
        return self.tp / (self.tp + self.fn) if self.tp + self.fn else 0.0

    @property
    def f1(self) -> float:
        p, r = self.precision, self.recall
        return 2 * p * r / (p + r) if p + r else 0.0

    @property
    def balanced(self) -> float:
        """Mean of the two recalls: 0.5 is a coin toss however lopsided the answers are."""
        specificity = self.tn / (self.tn + self.fp) if self.tn + self.fp else 0.0
        return (self.recall + specificity) / 2

    @property
    def mcc(self) -> float:
        """Matthews correlation: +1 perfect, 0 no better than guessing, -1 perfectly wrong.

        The ranking criterion, fixed before any score was read. Agreement would crown a
        detector that rejected everything, since Euan rejects two thirds; F1 would crown one
        that took everything. This rewards neither.
        """
        n = (self.tp + self.fp) * (self.tp + self.fn) * (self.tn + self.fp) * (self.tn + self.fn)
        return 0.0 if n == 0 else (self.tp * self.tn - self.fp * self.fn) / math.sqrt(n)

    @property
    def false_alarm_rate(self) -> float:
        """Of everything Euan rejected, how much the detector took."""
        return self.fp / (self.fp + self.tn) if self.fp + self.tn else 0.0


def evaluate(items: list[Item], params: Params) -> Score:
    tp = fp = fn = tn = 0
    for item in items:
        found = detect(list(item.candles), item.trigger, item.direction, params)
        took = bool(found and found.taken)
        if took and item.wanted:
            tp += 1
        elif took:
            fp += 1
        elif item.wanted:
            fn += 1
        else:
            tn += 1
    return Score(tp, fp, fn, tn)


# ---------------------------------------------------------------- the grid, fixed in advance

MIN_POLE_ATR = (1.5, 2.0, 2.5)
MIN_POLE_EFFICIENCY = (0.5, 0.6, 0.7)
MAX_FLAG_RANGE = (0.40, 0.60, 0.75)
MAX_RETRACE = (0.40, 0.55, 0.70)
REQUIRE = ((), ("break",), ("pin",), ("break", "retest"), ("break", "pin"))


def grid() -> list[Params]:
    """Every combination tried. Small on purpose: the more that are tried, the less a good one means."""
    return [Params(min_pole_atr=a, min_pole_efficiency=e, max_flag_range=r, max_retrace=t, require=q)
            for a, e, r, t, q in product(MIN_POLE_ATR, MIN_POLE_EFFICIENCY, MAX_FLAG_RANGE, MAX_RETRACE, REQUIRE)]


def search(items: list[Item], candidates: list[Params] | None = None) -> list[tuple[Params, Score]]:
    """Every combination scored on `items`, best first.

    Best means the highest Matthews correlation, which is the criterion fixed in advance
    because neither of the lazy detectors can win it. Ties go to the higher agreement,
    then to the detector asking for fewer conditions.
    """
    scored = [(p, evaluate(items, p)) for p in (candidates or grid())]
    scored.sort(key=lambda ps: (-ps[1].mcc, -ps[1].agreement, len(ps[0].require), ps[0].min_pole_atr))
    return scored


def always_reject(items: list[Item]) -> Score:
    """The baseline worth beating: reject everything the loose finder offered."""
    takes = sum(1 for i in items if i.wanted)
    return Score(tp=0, fp=0, fn=takes, tn=len(items) - takes)


def always_take(items: list[Item]) -> Score:
    """The loose finder's own answer: everything it offered is a flag."""
    takes = sum(1 for i in items if i.wanted)
    return Score(tp=takes, fp=len(items) - takes, fn=0, tn=0)


def always_take_bulls(items: list[Item]) -> Score:
    """Not a flag rule at all: take every bull candidate, reject every bear one.

    It is here because it turned out to describe the answers better than any shape does.
    """
    tp = sum(1 for i in items if i.direction == "bull" and i.wanted)
    fp = sum(1 for i in items if i.direction == "bull" and not i.wanted)
    fn = sum(1 for i in items if i.direction != "bull" and i.wanted)
    tn = sum(1 for i in items if i.direction != "bull" and not i.wanted)
    return Score(tp, fp, fn, tn)


def breakdown(items: list[Item], params: Params, key) -> dict[str, Score]:
    """The same score, split by whatever `key` returns for an item."""
    groups: dict[str, list[Item]] = {}
    for item in items:
        groups.setdefault(str(key(item)), []).append(item)
    return {k: evaluate(v, params) for k, v in sorted(groups.items())}


def disagreements(items: list[Item], params: Params) -> dict[str, list[Item]]:
    """Matches, misses and false alarms, so the report can show what they look like."""
    out: dict[str, list[Item]] = {"match": [], "miss": [], "false alarm": [], "agreed reject": []}
    for item in items:
        found = detect(list(item.candles), item.trigger, item.direction, params)
        took = bool(found and found.taken)
        if took and item.wanted:
            out["match"].append(item)
        elif took:
            out["false alarm"].append(item)
        elif item.wanted:
            out["miss"].append(item)
        else:
            out["agreed reject"].append(item)
    return out


# ---------------------------------------------------------------- what the grid finds on noise


def predictions(items: list[Item], params_list: list[Params]) -> list[list[bool]]:
    """Each combination's take or reject on each item. The answers are not read here."""
    return [[bool((d := detect(list(i.candles), i.trigger, i.direction, p)) and d.taken) for i in items]
            for p in params_list]


def null_best_mcc(items: list[Item], runs: int = 1000, seed: int = 0,
                  params_list: list[Params] | None = None) -> tuple[list[float], float]:
    """Shuffle the answers `runs` times and keep the best correlation the whole grid reaches.

    This is what "the best of 405 combinations" is worth when there is nothing to find: the
    detectors are unchanged, only the answers are reshuffled, so any correlation left is the
    grid searching noise. Returns the distribution and the real best on the same items.
    """
    import numpy as np

    params_list = params_list or grid()
    preds = np.array(predictions(items, params_list), dtype=float)  # (combinations, items)
    truth = np.array([i.wanted for i in items], dtype=float)
    rng = np.random.default_rng(seed)

    def best(y: "np.ndarray") -> float:
        tp = preds @ y
        fp = preds @ (1 - y)
        fn = (1 - preds) @ y
        tn = (1 - preds) @ (1 - y)
        denom = np.sqrt((tp + fp) * (tp + fn) * (tn + fp) * (tn + fn))
        with np.errstate(divide="ignore", invalid="ignore"):
            mcc = np.where(denom > 0, (tp * tn - fp * fn) / denom, 0.0)
        return float(mcc.max())

    shuffled = truth.copy()
    nulls = []
    for _ in range(runs):
        rng.shuffle(shuffled)
        nulls.append(best(shuffled))
    return nulls, best(truth)


MIN_TAKES = 5  # fewer takes than this in the tuning half and there is nothing to fit


@dataclass(frozen=True)
class Fitted:
    """One complete fit: what was chosen, how it scored, and what the same search finds on noise."""

    name: str
    train: list[Item]
    test: list[Item]
    params: Params | None
    on_train: Score
    on_test: Score
    null_mean: float = 0.0
    null_95: float = 0.0
    null_beat: float = 0.0  # share of reshuffles that did at least as well as the real answers
    note: str = ""

    @property
    def fitted(self) -> bool:
        return self.params is not None


def fit(items: list[Item], name: str, null_runs: int = 0) -> Fitted:
    """Tune on the first 70% of `items` by date, score once on the rest, and test the search itself."""
    train, test = split(items)
    takes = sum(1 for i in train if i.wanted)
    if takes < MIN_TAKES:
        return Fitted(name, train, test, None, Score(), Score(),
                      note=f"only {takes} takes in the tuning half: too few to fit anything to")
    params, on_train = search(train)[0]
    on_test = evaluate(test, params)
    mean = p95 = beat = 0.0
    if null_runs:
        try:
            nulls, real = null_best_mcc(train, runs=null_runs, params_list=grid())
        except ImportError:
            pass
        else:
            nulls.sort()
            mean = sum(nulls) / len(nulls)
            p95 = nulls[int(len(nulls) * 0.95)]
            beat = sum(1 for n in nulls if n >= real) / len(nulls)
    return Fitted(name, train, test, params, on_train, on_test, mean, p95, beat)
