"""What Euan's three tick boxes say, and whether the detector sees the same things.

The boxes — pole broke a level, retest of the level, pin at the end of the flag — were only
used on the second batch, so every number here is computed on that batch alone. Mixing in the
first 200, where no box was ticked, would read as 200 confident "no"s that were never given.

No trade outcome is read here either.
"""

from __future__ import annotations

import itertools
import math
from dataclasses import dataclass

from agent_desk.flags.detector import LevelParams, Params, detect
from agent_desk.flags.labels import TICKS
from agent_desk.flags.tune import Item

FIRST_BATCH = "candidates"  # the batch that was answered before the boxes were used


def ticked_items(items: list[Item]) -> list[Item]:
    """Only the answers given with the tick boxes in play."""
    return [i for i in items if i.batch != FIRST_BATCH]


def correlation(tp: int, fp: int, fn: int, tn: int) -> float:
    d = (tp + fp) * (tp + fn) * (tn + fp) * (tn + fn)
    return 0.0 if d == 0 else (tp * tn - fp * fn) / math.sqrt(d)


def wilson(hits: int, n: int, z: float = 1.96) -> tuple[float, float]:
    """A 95% interval for a proportion that behaves near 0 and 1, where the normal one does not."""
    if n == 0:
        return (0.0, 0.0)
    p = hits / n
    d = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / d
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (centre - half, centre + half)


@dataclass(frozen=True)
class TickSplit:
    """How one tick box divides the answers it was given on."""

    name: str
    ticked: int
    ticked_takes: int
    unticked: int
    unticked_takes: int

    @property
    def rate_ticked(self) -> float:
        return self.ticked_takes / self.ticked if self.ticked else 0.0

    @property
    def rate_unticked(self) -> float:
        return self.unticked_takes / self.unticked if self.unticked else 0.0

    @property
    def interval(self) -> tuple[float, float]:
        return wilson(self.ticked_takes, self.ticked)

    @property
    def correlation(self) -> float:
        return correlation(self.ticked_takes, self.ticked - self.ticked_takes,
                           self.unticked_takes, self.unticked - self.unticked_takes)


def split_by_tick(items: list[Item], name: str) -> TickSplit:
    on = [i for i in items if i.ticks.get(name)]
    off = [i for i in items if not i.ticks.get(name)]
    return TickSplit(name, len(on), sum(1 for i in on if i.wanted), len(off), sum(1 for i in off if i.wanted))


def tick_table(items: list[Item]) -> list[TickSplit]:
    return [split_by_tick(items, name) for name in TICKS]


@dataclass(frozen=True)
class Agreement:
    """The detector's version of a feature against Euan's tick for it."""

    name: str
    both: int
    detector_only: int
    his_only: int
    neither: int

    @property
    def total(self) -> int:
        return self.both + self.detector_only + self.his_only + self.neither

    @property
    def agreement(self) -> float:
        return (self.both + self.neither) / self.total if self.total else 0.0

    @property
    def correlation(self) -> float:
        return correlation(self.both, self.detector_only, self.his_only, self.neither)


def seen_by_detector(items: list[Item], params: Params) -> dict[str, Agreement]:
    """Where the detector's level break, retest and pin land against the boxes he ticked."""
    counts = {name: [0, 0, 0, 0] for name in TICKS}
    for item in items:
        found = detect(list(item.candles), item.trigger, item.direction, params)
        mine = {"broke_level": bool(found and found.broke_level), "retest": bool(found and found.retest),
                "pin_at_end": bool(found and found.pin)}
        for name in TICKS:
            his = item.ticks.get(name, False)
            counts[name][0 if (mine[name] and his) else 1 if mine[name] else 2 if his else 3] += 1
    return {name: Agreement(name, *c) for name, c in counts.items()}


# ---------------------------------------------------------------- which pivots does he mean?

SIDE_BARS = (2, 3, 4)
PROMINENCE = (0.0, 1.0, 2.0)
AGE = (0, 10, 25)
TOUCHES = (1, 2, 3)


def level_grid() -> list[LevelParams]:
    """Every way of asking for a stricter level, fixed before any score was read."""
    return [LevelParams(side_bars=s, min_prominence_atr=p, min_age_bars=a, min_touches=t)
            for s, p, a, t in itertools.product(SIDE_BARS, PROMINENCE, AGE, TOUCHES)]


def search_levels(items: list[Item], shape: Params) -> list[tuple[LevelParams, Agreement]]:
    """Score every level definition against his level tick, best correlation first."""
    out = []
    for lp in level_grid():
        params = Params(min_pole_atr=shape.min_pole_atr, min_pole_efficiency=shape.min_pole_efficiency,
                        max_flag_range=shape.max_flag_range, max_retrace=shape.max_retrace, level=lp)
        out.append((lp, seen_by_detector(items, params)["broke_level"]))
    out.sort(key=lambda x: -x[1].correlation)
    return out
