"""Is a result distinguishable from noise?

Every number in the pin study is a sample mean of R multiples, so it carries a standard error.
A strategy with 30 trades and an average of +0.3R sounds good and means almost nothing.

- `standard_error`: the sample standard deviation of R divided by the square root of the count.
- `t_stat`: average R over that standard error. Roughly, above 2 is worth a second look.
- `bootstrap_ci`: resample the trades with replacement and take the 2.5th and 97.5th percentiles
  of the resampled averages. This makes no assumption that R multiples are normally distributed,
  which they are not: most are exactly -1 and a few are large and positive.
- `breakeven_win_rate`: the win rate a fixed R strategy needs just to pay for itself, from the
  average winner and loser actually realised, so costs are already inside the numbers.

An interval that includes zero means the data cannot tell this result apart from chance.
"""

from __future__ import annotations

import math
import random
import statistics
from dataclasses import dataclass


@dataclass(frozen=True)
class Significance:
    n: int
    mean_r: float | None
    std_error: float | None
    t_stat: float | None
    ci_low: float | None
    ci_high: float | None
    breakeven_win_rate: float | None
    win_rate: float | None

    @property
    def includes_zero(self) -> bool:
        """True when the confidence interval spans zero, or there is not enough data to say."""
        if self.ci_low is None or self.ci_high is None:
            return True
        return self.ci_low <= 0 <= self.ci_high

    @property
    def verdict(self) -> str:
        if self.n < MIN_TRADES:
            return f"too few trades ({self.n})"
        return "not distinguishable from noise" if self.includes_zero else "significant"


MIN_TRADES = 10  # below this the interval is meaningless however wide it is


def standard_error(values: list[float]) -> float | None:
    if len(values) < 2:
        return None
    sd = statistics.stdev(values)
    return sd / math.sqrt(len(values)) if sd else 0.0


def t_stat(values: list[float]) -> float | None:
    se = standard_error(values)
    if se is None or se == 0:
        return None
    return statistics.mean(values) / se


def bootstrap_ci(values: list[float], runs: int = 10_000, level: float = 0.95, seed: int = 0) -> tuple[float, float] | None:
    """Percentile bootstrap interval for the mean. None when there is nothing to resample."""
    n = len(values)
    if n < 2:
        return None
    rng = random.Random(seed)
    means = []
    for _ in range(runs):
        means.append(sum(values[rng.randrange(n)] for _ in range(n)) / n)
    means.sort()
    tail = (1 - level) / 2
    lo = means[max(int(tail * runs) - 1, 0)]
    hi = means[min(int((1 - tail) * runs), runs - 1)]
    return lo, hi


def breakeven_win_rate(r_multiples: list[float]) -> float | None:
    """The win rate these average winners and losers would need to break even.

    Losers are usually a touch worse than -1R once the spread and slippage are paid, and winners a
    touch under the nominal target, so this is the honest bar the win rate has to clear.
    """
    wins = [r for r in r_multiples if r > 0]
    losses = [-r for r in r_multiples if r <= 0]
    if not wins or not losses:
        return None
    avg_win, avg_loss = statistics.mean(wins), statistics.mean(losses)
    return avg_loss / (avg_win + avg_loss) if (avg_win + avg_loss) else None


def assess(r_multiples: list[float], runs: int = 10_000, seed: int = 0) -> Significance:
    n = len(r_multiples)
    if n == 0:
        return Significance(0, None, None, None, None, None, None, None)
    ci = bootstrap_ci(r_multiples, runs, seed=seed) if n >= 2 else None
    return Significance(
        n=n, mean_r=statistics.mean(r_multiples), std_error=standard_error(r_multiples),
        t_stat=t_stat(r_multiples), ci_low=ci[0] if ci else None, ci_high=ci[1] if ci else None,
        breakeven_win_rate=breakeven_win_rate(r_multiples),
        win_rate=sum(1 for r in r_multiples if r > 0) / n,
    )
