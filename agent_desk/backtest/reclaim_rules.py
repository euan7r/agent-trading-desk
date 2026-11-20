"""Break and reclaim, exactly as `config/setup_break_and_reclaim.md` pre-registers it.

The sequence, all on 4 hour bars and all on completed ones:

    level  ->  break  ->  hold  ->  manipulation  ->  reclaim (entry)

Nothing here reads a bar after the one it is deciding on, and no threshold in this file was
chosen by looking at a result. They come from the spec, which was written and committed before
any data for this setup was touched. If a number here disagrees with the spec, the spec is right
and this is a bug.

Three things the spec records rather than requires — the daily context, the 1 hour flag, and how
quickly the reclaim came — ride along on every signal so the report can split the same trades by
them afterwards. None of them changes position size: measuring a feature and sizing by it in the
same run makes the answer unreadable.
"""

from __future__ import annotations

from bisect import bisect_right
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from agent_desk import features as feat
from agent_desk.backtest.rules import Signal
from agent_desk.flags.candidates import atr_series
from agent_desk.schemas import Candle, Setup, Side

# Every number below is from the spec. None of them is tuned.
SWING_SIDE_BARS = 2
BREAK_ATR = 0.25  # how far beyond the level the breaking candle must close
VISIT_ATR = 0.25  # how near the level counts as a visit
HOLD_MIN, HOLD_MAX = 1, 12  # 4 hour bars between the break and the manipulation
RECLAIM_MAX = 10  # 4 hour bars between the manipulation and the reclaim
WICK_SHARE = 0.5  # the manipulation candle's lower wick, as a share of its range
STOP_BUFFER_ATR = 0.1  # below the signal day's low, in daily ATRs
ATR_PERIOD = 14
HISTORY_BARS = 200  # 4 hour bars kept for finding levels
FLAG_BARS = (3, 12)  # 1 hour bars a flag may run for
FLAG_RETRACE = 1 / 3  # and how much of the leg it may give back
MIN_HISTORY = 60


@dataclass
class Sequence:
    """One broken level, working its way towards a reclaim or towards being voided."""

    level: float
    broke_at: int  # index in the rolling window
    reclaim_high: float
    manipulated_at: int | None = None
    manipulation_time: datetime | None = None


@dataclass(frozen=True)
class ReclaimParams:
    """Trade mechanics and the pre-registered alternatives. Not thresholds: those are the spec's."""

    target_r: float = 3.0
    min_rejections: int = 1  # 1 = a swing high is enough; 2 = it must have been revisited
    require_flag: bool = False  # the alternative where the 1 hour flag gates the trade


def is_swing_high(window: list[Candle], i: int, side: int = SWING_SIDE_BARS) -> bool:
    """A fractal high, confirmed: `side` bars either side have closed and none is higher."""
    if i < side or i + side >= len(window):
        return False
    here = window[i].high
    return (all(here > window[j].high for j in range(i - side, i))
            and all(here >= window[j].high for j in range(i + 1, i + side + 1)))


def visits(window: list[Candle], level: float, upto: int, near: float, skip: int) -> int:
    """Distinct visits to the level before `upto`: price enters the band and leaves it again."""
    count, inside = 0, False
    for j in range(upto):
        if j == skip:
            continue
        candle = window[j]
        touching = candle.low - near <= level <= candle.high + near
        if touching and not inside:
            count += 1
        inside = touching
    return count


def flag_before(h1: list[Candle], low: float, high: float) -> bool:
    """A shallow 1 hour consolidation at the top of the leg: 3 to 12 bars giving back under a third."""
    leg = high - low
    if leg <= 0:
        return False
    for bars in range(FLAG_BARS[0], FLAG_BARS[1] + 1):
        if len(h1) < bars:
            break
        tail = h1[-bars:]
        if min(c.low for c in tail) >= high - FLAG_RETRACE * leg and max(c.high for c in tail) <= high + leg:
            return True
    return False


def daily_context(daily: list[Candle]) -> str:
    """Which of the four things Euan looks at on the daily was in force. Recorded, never required."""
    if len(daily) < 6:
        return "none"
    last, prev = daily[-1], daily[-2]
    pin = feat.pin_bar(last, 0.5)
    if pin == "bullish":
        return "pin"
    if last.close > prev.high and last.open < prev.close and last.close > last.open:
        return "engulfing"
    if last.low < min(c.low for c in daily[-6:-1]) and last.close > prev.close:
        return "sweep"
    swings = feat.label_swings(feat.swing_points(daily[-40:], 2, 2))
    if feat.trend_from_swings(swings) == "up":
        return "trend"
    return "none"


class ReclaimRules:
    """One per pair. The engine feeds completed 4 hour bars in order."""

    def __init__(self, instrument: str, daily: list[Candle], params: ReclaimParams | None = None,
                 h1: list[Candle] | None = None):
        self.instrument = instrument
        self.p = params or ReclaimParams()
        self.daily = sorted((c for c in daily if c.complete), key=lambda c: c.time)
        self._daily_times = [c.time for c in self.daily]
        self.h1 = sorted((c for c in (h1 or []) if c.complete), key=lambda c: c.time)
        self._h1_times = [c.time for c in self.h1]
        self.window: list[Candle] = []
        self.active: list[Sequence] = []
        self.signals: list[Signal] = []

    # ------------------------------------------------------------------ helpers

    def _daily_upto(self, when: datetime) -> list[Candle]:
        """Daily candles that had closed by `when`. A daily candle closes about 20 hours after its stamp."""
        return self.daily[: bisect_right(self._daily_times, when - timedelta(hours=20))]

    def _h1_upto(self, when: datetime) -> list[Candle]:
        return self.h1[: bisect_right(self._h1_times, when)]

    def _levels(self, upto: int, near: float) -> list[float]:
        """Swing highs confirmed by bars that have closed, rejected often enough to count.

        `upto` is the newest index that can still be a confirmed pivot: two bars after it have to
        have closed, so it is always at least two bars behind the bar being decided on.
        """
        out = []
        for i in range(SWING_SIDE_BARS, upto + 1):
            if not is_swing_high(self.window, i):
                continue
            if self.p.min_rejections > 1 and visits(self.window, self.window[i].high, upto, near, i) < self.p.min_rejections - 1:
                continue
            out.append(self.window[i].high)
        return out

    # ------------------------------------------------------------------ the sequence

    def feed(self, bar: Candle) -> Signal | None:
        if not bar.complete:
            return None
        self.window.append(bar)
        if len(self.window) > HISTORY_BARS:
            drop = len(self.window) - HISTORY_BARS
            self.window = self.window[drop:]
            for seq in self.active:
                seq.broke_at -= drop
                if seq.manipulated_at is not None:
                    seq.manipulated_at -= drop
            self.active = [s for s in self.active if s.broke_at >= 0]
        if len(self.window) < MIN_HISTORY:
            return None

        now = len(self.window) - 1
        atrs = atr_series(self.window)
        atr = atrs[now] or 0.0
        if atr <= 0:
            return None
        near = VISIT_ATR * atr

        signal = self._advance(bar, now, atr, near)
        self._open_sequences(bar, now, atr, near)
        return signal

    def _open_sequences(self, bar: Candle, now: int, atr: float, near: float) -> None:
        """A close through a qualifying level starts a sequence."""
        prev_close = self.window[now - 1].close
        for level in self._levels(now - SWING_SIDE_BARS, near):
            if bar.close <= level + BREAK_ATR * atr or prev_close > level:
                continue
            if any(abs(s.level - level) <= 1e-12 for s in self.active):
                continue
            self.active.append(Sequence(level=level, broke_at=now, reclaim_high=bar.high))

    def _advance(self, bar: Candle, now: int, atr: float, near: float) -> Signal | None:
        """Move every live sequence on, and fire if one reclaims."""
        still: list[Sequence] = []
        fired: Signal | None = None
        for seq in self.active:
            age = now - seq.broke_at
            if seq.manipulated_at is None:
                if bar.close < seq.level:  # gave the level back before manipulating
                    continue
                seq.reclaim_high = max(seq.reclaim_high, bar.high)
                if age > HOLD_MAX:
                    continue
                if age >= HOLD_MIN and self._is_manipulation(bar, seq.level):
                    seq.manipulated_at = now
                    seq.manipulation_time = bar.time
                still.append(seq)
                continue

            since = now - seq.manipulated_at
            if since > RECLAIM_MAX or bar.close < seq.level:
                continue
            if since >= 1 and bar.high >= seq.reclaim_high and fired is None:
                fired = self._signal(bar, seq, since, atr)
                continue
            still.append(seq)
        self.active = still
        return fired

    @staticmethod
    def _is_manipulation(bar: Candle, level: float) -> bool:
        rng = bar.high - bar.low
        if rng <= 0:
            return False
        lower = (min(bar.open, bar.close) - bar.low) / rng
        return bar.low < level <= bar.close and lower >= WICK_SHARE

    def _signal(self, bar: Candle, seq: Sequence, since: int, atr: float) -> Signal | None:
        daily = self._daily_upto(seq.manipulation_time or bar.time)
        if len(daily) < ATR_PERIOD + 2:
            return None
        daily_atr = feat.atr(daily[-60:], ATR_PERIOD) or 0.0
        if daily_atr <= 0:
            return None
        stop = daily[-1].low - STOP_BUFFER_ATR * daily_atr
        if stop >= bar.close:
            return None

        h1 = self._h1_upto(bar.time)
        low = min(c.low for c in self.window[seq.manipulated_at:]) if seq.manipulated_at is not None else bar.low
        has_flag = flag_before(h1, low, seq.reclaim_high) if h1 else False
        if self.p.require_flag and not has_flag:
            return None
        context = daily_context(daily)

        signal = Signal(
            instrument=self.instrument, setup=Setup.BREAK_AND_RECLAIM, side=Side.LONG, time=bar.time,
            stop=stop, target=0.0,  # the engine places it target_r from the realised entry
            conviction=1.0,  # fixed size: the recorded features are measured, never sized by
            daily_atr=daily_atr, counter_trend=False,
            note=(f"level {seq.level:.5f}, held {seq.manipulated_at - seq.broke_at} bars, "
                  f"reclaimed in {since}, daily {context}, 1H flag {'yes' if has_flag else 'no'}"),
            variant=f"flag={'yes' if has_flag else 'no'};ctx={context};reclaim={since}",
            target_r=self.p.target_r,
        )
        self.signals.append(signal)
        return signal


def rules_factory(params: ReclaimParams, h1: dict[str, list[Candle]] | None = None):
    """A factory `run_backtest` can use to build one ReclaimRules per pair."""
    def make(pair: str, mids: list[Candle]) -> ReclaimRules:
        return ReclaimRules(pair, mids, params, (h1 or {}).get(pair))
    return make
