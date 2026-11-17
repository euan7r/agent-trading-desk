"""A deliberately loose 4H bull and bear flag finder, for calibration only.

This finds *candidates*, not trades: a pole followed by a consolidation, in both
directions, with thresholds set wide enough that it over-generates on purpose. A
stratified sample of them is labelled by eye in `dashboard/label_flags.py`, and only
then is a strict detector tuned to agree with those answers.

Two rules this module keeps:

* nothing after the trigger candle is ever read, so a candidate is exactly what was
  on the screen at that moment;
* no trade outcome is read at all, in this file or anywhere in `agent_desk/flags/`.

The window of candles each candidate carries is stored with it, so the labelled set
is reproducible from the committed JSON alone, without the gitignored history.
"""

from __future__ import annotations

import json
import random
from dataclasses import asdict, dataclass
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

from agent_desk.backtest.data import PAIRS, Bar, History
from agent_desk.config import PROJECT_ROOT
from agent_desk.features import true_ranges
from agent_desk.schemas import Candle

LABELS_DIR = PROJECT_ROOT / "data" / "labels"
CANDIDATES_FILE = LABELS_DIR / "candidates.json"

# Phase 1 is in sample only: the walk forward and holdout years are not looked at.
START = date(2014, 1, 1)
END = date(2021, 1, 1)

# Deliberately loose. These are not the detector's thresholds; they are a wide net.
ATR_PERIOD = 14
POLE_BARS = range(3, 11)  # 3 to 10 four hour bars: half a day to under two days
FLAG_BARS = range(3, 13)  # 3 to 12 bars of consolidation after it
MIN_POLE_ATR = 1.5  # the pole is at least this many ATRs tall
MIN_POLE_EFFICIENCY = 0.5  # net move divided by the ground covered, so the pole is one way
MAX_FLAG_RANGE = 0.75  # the flag's whole range, as a fraction of the pole's height
MAX_RETRACE = 0.70  # the flag may not give back more of the pole than this
MAX_EXTENSION = 0.25  # nor run on more than this far past the pole: that is a new leg, not a pause
MIN_GAP_BARS = 12  # two candidates in one pair and direction must be this far apart

WINDOW_BARS = 80  # bars of context shown on the labelling page, ending at the trigger
SAMPLE_SIZE = 200
SEED = 7

BULL, BEAR = "bull", "bear"


@dataclass(frozen=True)
class Candidate:
    """One loose flag: the pole, the consolidation, and the bar it would be judged on."""

    id: str
    pair: str
    direction: str
    trigger_time: datetime
    year: int
    pole_bars: int
    flag_bars: int
    pole_atr: float  # the pole's height, in ATRs
    retrace: float  # how much of the pole the flag gave back, 0 to 1

    def key(self) -> tuple[str, int, str]:
        """The stratification cell: pair, year, direction."""
        return (self.pair, self.year, self.direction)


# ---------------------------------------------------------------- indicators


def atr_series(candles: list[Candle], period: int = ATR_PERIOD) -> list[float | None]:
    """Wilder's ATR at every bar, None until there are enough bars. Same recursion as `features.atr`."""
    if period <= 0:
        raise ValueError("period must be positive")
    out: list[float | None] = [None] * len(candles)
    trs = true_ranges(candles)[1:]  # the first candle has no previous close
    if len(trs) < period:
        return out
    value = sum(trs[:period]) / period
    out[period] = value
    for i, tr in enumerate(trs[period:], start=period + 1):
        value = (value * (period - 1) + tr) / period
        out[i] = value
    return out


# ---------------------------------------------------------------- the loose pattern


def _pole(candles: list[Candle], a: int, b: int, direction: str, atr_value: float) -> tuple[float, float] | None:
    """Height and efficiency of the move over bars [a, b], or None if it is not a pole."""
    start = candles[a].open
    end = candles[b].close
    height = (end - start) if direction == BULL else (start - end)
    if height <= 0 or height < MIN_POLE_ATR * atr_value:
        return None
    travel = sum(c.high - c.low for c in candles[a : b + 1])
    if travel <= 0:
        return None
    efficiency = height / travel
    if efficiency < MIN_POLE_EFFICIENCY:
        return None
    return height, efficiency


def _flag(candles: list[Candle], a: int, b: int, direction: str, pole_end: float, height: float) -> float | None:
    """How much of the pole the consolidation over bars [a, b] gave back, or None if it is not a flag."""
    high = max(c.high for c in candles[a : b + 1])
    low = min(c.low for c in candles[a : b + 1])
    if high - low > MAX_FLAG_RANGE * height:
        return None
    if direction == BULL:
        retrace = (pole_end - low) / height
        extension = (high - pole_end) / height
    else:
        retrace = (high - pole_end) / height
        extension = (pole_end - low) / height
    if retrace < 0 or retrace > MAX_RETRACE or extension > MAX_EXTENSION:
        return None
    return retrace


def _match(candles: list[Candle], atrs: list[float | None], t: int, direction: str) -> tuple[int, int, float, float] | None:
    """A pole and flag ending at bar `t`, as (pole_bars, flag_bars, pole_atr, retrace).

    The shortest consolidation and the shortest pole that qualify win, so the shape is
    described by its smallest version rather than by whatever quiet bars happen to sit
    behind it. Nothing in phase 1 depends on these numbers; they are there to read.
    """
    for f in FLAG_BARS:
        pole_end_i = t - f
        if pole_end_i < 0:
            break
        for p in POLE_BARS:
            a = pole_end_i - p + 1
            if a < 1:
                break
            atr_value = atrs[a]
            if not atr_value:
                continue
            pole = _pole(candles, a, pole_end_i, direction, atr_value)
            if pole is None:
                continue
            height, _ = pole
            retrace = _flag(candles, t - f + 1, t, direction, candles[pole_end_i].close, height)
            if retrace is None:
                continue
            return p, f, height / atr_value, retrace
    return None


def find_candidates(bars: list[Bar], pair: str, start: date = START, end: date = END) -> list[Candidate]:
    """Every loose flag whose trigger bar closes inside [start, end). Reads no bar after the trigger."""
    candles = [b.mid for b in bars]
    atrs = atr_series(candles)
    lo = datetime(start.year, start.month, start.day, tzinfo=timezone.utc)
    hi = datetime(end.year, end.month, end.day, tzinfo=timezone.utc)
    out: list[Candidate] = []
    last: dict[str, int] = {}
    for t, candle in enumerate(candles):
        if not (lo <= candle.time < hi):
            continue
        for direction in (BULL, BEAR):
            if t - last.get(direction, -MIN_GAP_BARS) < MIN_GAP_BARS:
                continue
            found = _match(candles, atrs, t, direction)
            if found is None:
                continue
            p, f, pole_atr, retrace = found
            stamp = candle.time.strftime("%Y%m%dT%H%MZ")
            out.append(Candidate(id=f"{pair}-{stamp}-{direction}", pair=pair, direction=direction,
                                 trigger_time=candle.time, year=candle.time.year, pole_bars=p, flag_bars=f,
                                 pole_atr=round(pole_atr, 2), retrace=round(retrace, 3)))
            last[direction] = t
    return out


# ---------------------------------------------------------------- sampling and the file


def stratified_sample(candidates: list[Candidate], size: int = SAMPLE_SIZE, seed: int = SEED,
                      shuffle: bool = True) -> list[Candidate]:
    """Up to `size` candidates spread as evenly as the cells allow over pair, year and direction.

    One is taken from each cell in turn until the quota is met, so a thin cell never
    starves a fat one and a fat one never dominates.

    With `shuffle` the result is then shuffled, so the labelling order does not march
    through one pair and year at a time. Without it the round robin order survives, which
    is what a batch meant to be labelled until boredom wants: stop anywhere and what you
    have answered is still spread evenly over the cells.
    """
    rng = random.Random(seed)
    cells: dict[tuple[str, int, str], list[Candidate]] = {}
    for c in candidates:
        cells.setdefault(c.key(), []).append(c)
    order = sorted(cells)
    for key in order:  # a fixed cell order, so the input's order cannot change the draw
        cells[key].sort(key=lambda c: c.trigger_time)
        rng.shuffle(cells[key])

    picked: list[Candidate] = []
    while len(picked) < size and any(cells[k] for k in order):
        for k in order:
            if len(picked) >= size:
                break
            if cells[k]:
                picked.append(cells[k].pop())
    if shuffle:
        rng.shuffle(picked)
    return picked


def window(bars: list[Bar], trigger_time: datetime, count: int = WINDOW_BARS) -> list[Bar]:
    """The `count` bars ending at the trigger bar. Never returns a bar after it."""
    index = next((i for i, b in enumerate(bars) if b.time == trigger_time), None)
    if index is None:
        raise KeyError(f"no bar at {trigger_time.isoformat()}")
    return bars[max(0, index - count + 1) : index + 1]


def digits_for(pair: str) -> int:
    return 3 if pair.endswith("_JPY") else 5


def build(history: History, pairs: list[str] | None = None, start: date = START, end: date = END,
          size: int | None = SAMPLE_SIZE, seed: int = SEED, directions: tuple[str, ...] = (BULL, BEAR),
          exclude: set[str] | None = None, shuffle: bool = True) -> dict[str, Any]:
    """Find, sample and pack the candidates, each carrying the candles the labeller will see.

    `directions` and `exclude` are what makes a second batch possible: ask for the bulls the
    first batch did not take, and nothing already labelled comes round again.
    """
    pairs = pairs or PAIRS
    found: list[Candidate] = []
    bars_by_pair: dict[str, list[Bar]] = {}
    for pair in pairs:
        bars_by_pair[pair] = history.bars(pair, "H4", start, end)
        found += find_candidates(bars_by_pair[pair], pair, start, end)

    pool = [c for c in found if c.direction in directions and c.id not in (exclude or set())]
    picked = stratified_sample(pool, len(pool) if size is None else size, seed, shuffle)
    digits = {p: digits_for(p) for p in pairs}
    packed = []
    for c in picked:
        win = window(bars_by_pair[c.pair], c.trigger_time)
        d = digits[c.pair]
        row = asdict(c)
        row["trigger_time"] = c.trigger_time.isoformat()
        row["digits"] = d
        row["candles"] = [[round(m.open, d), round(m.high, d), round(m.low, d), round(m.close, d)]
                          for m in (b.mid for b in win)]
        packed.append(row)

    cells: dict[str, int] = {}
    for c in found:
        cells[f"{c.pair} {c.year} {c.direction}"] = cells.get(f"{c.pair} {c.year} {c.direction}", 0) + 1
    return {
        "generated": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "window_bars": WINDOW_BARS,
        "granularity": "H4",
        "period": [start.isoformat(), end.isoformat()],
        "seed": seed,
        "found": len(found),
        "pool": len(pool),
        "directions": list(directions),
        "ordered": "round robin over the cells" if not shuffle else "shuffled",
        "sampled": len(packed),
        "thresholds": {
            "atr_period": ATR_PERIOD, "pole_bars": [POLE_BARS.start, POLE_BARS.stop - 1],
            "flag_bars": [FLAG_BARS.start, FLAG_BARS.stop - 1], "min_pole_atr": MIN_POLE_ATR,
            "min_pole_efficiency": MIN_POLE_EFFICIENCY, "max_flag_range": MAX_FLAG_RANGE,
            "max_retrace": MAX_RETRACE, "max_extension": MAX_EXTENSION, "min_gap_bars": MIN_GAP_BARS,
        },
        "found_by_cell": dict(sorted(cells.items())),
        "candidates": packed,
    }


def write(payload: dict[str, Any], path: Path = CANDIDATES_FILE) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=1), encoding="utf-8")
    return path


def read(path: Path = CANDIDATES_FILE) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def batches(directory: Path | None = None) -> list[Path]:
    """Every candidate file, first batch first. `candidates.json` sorts before `candidates_*.json`."""
    return sorted((directory or LABELS_DIR).glob("candidates*.json"))


def read_all(directory: Path | None = None, files: list[Path] | None = None) -> dict[str, Any]:
    """Every batch as one set, in batch order, with any id that appears twice kept once.

    A second batch is simply another file: the labelling page reads them all and carries on
    into the new one once the first is answered.
    """
    files = files if files is not None else batches(directory)
    if not files:
        raise FileNotFoundError(f"no candidate files in {directory or LABELS_DIR}")
    merged: dict[str, Any] = {}
    rows: list[dict[str, Any]] = []
    seen: set[str] = set()
    for path in files:
        payload = read(path)
        merged = merged or dict(payload)
        for row in payload["candidates"]:
            if row["id"] in seen:
                continue
            seen.add(row["id"])
            rows.append(dict(row, batch=path.stem))
    merged["candidates"] = rows
    merged["sampled"] = len(rows)
    merged["batches"] = [p.name for p in files]
    return merged


def rescale(candles: list[list[float]], base: float = 100.0) -> list[list[float]]:
    """A window rescaled so its first close is `base`.

    The shape of every candle survives exactly; the price level, which would name the
    pair on sight, does not. Used by the labelling page, which must stay blind.
    """
    if not candles:
        return []
    first = candles[0][3]
    if first <= 0:
        raise ValueError("the window opens at a non-positive price")
    return [[round(v * base / first, 4) for v in bar] for bar in candles]
