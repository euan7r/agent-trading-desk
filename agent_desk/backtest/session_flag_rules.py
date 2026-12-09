"""The New York session flag, exactly as `config/setup_ny_session_flag.md` pre-registers it.

A 4 hour close above the previous session's high, a flag by the detector phase 1 fitted, and the
bar that completes the flag falling inside the named session. Stop below the previous session's
low. The session filter is the hypothesis; everything else is held still.

No threshold here was chosen by looking at a result. The flag thresholds are phase 1's, the rest
come from the specification, which was committed before the session breakdown was even finished.
"""

from __future__ import annotations

from bisect import bisect_left
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from agent_desk import features as feat
from agent_desk.backtest.flag_rules import FITTED
from agent_desk.backtest.rules import Signal
from agent_desk.flags.detector import detect
from agent_desk.schemas import Candle, Setup, Side

SESSIONS = feat.SESSIONS  # tokyo, london, new_york, as the desk already defines them
STOP_BUFFER_ATR = 0.1
ATR_PERIOD = 14
WINDOW_BARS = 80  # the detector was fitted on windows of this length
MIN_BARS = 60
LOOK_BACK_DAYS = 4  # far enough back to always find a session that has closed


@dataclass(frozen=True)
class SessionFlagParams:
    """The session is the hypothesis. The rest is fixed by the spec."""

    session: str | None = "new_york"  # None is the control: no session condition at all
    target_r: float = 3.0


def session_bounds(name: str, day: date) -> tuple[datetime, datetime]:
    """One session's start and end on a given local day, in UTC."""
    tz_name, start, end = SESSIONS[name]
    tz = ZoneInfo(tz_name)
    begin = datetime.combine(day, time(start.hour, start.minute), tzinfo=tz)
    finish = datetime.combine(day, time(end.hour, end.minute), tzinfo=tz)
    return begin.astimezone(timezone.utc), finish.astimezone(timezone.utc)


def previous_session(when: datetime) -> tuple[str, datetime, datetime] | None:
    """The most recent session that had already closed at `when`. Never reads into the future."""
    best: tuple[str, datetime, datetime] | None = None
    for name in SESSIONS:
        tz = ZoneInfo(SESSIONS[name][0])
        local_day = when.astimezone(tz).date()
        for back in range(LOOK_BACK_DAYS):
            day = local_day - timedelta(days=back)
            if day.weekday() >= 5:
                continue
            begin, finish = session_bounds(name, day)
            if finish <= when and (best is None or finish > best[2]):
                best = (name, begin, finish)
    return best


def range_of(bars: list[Candle], times: list[datetime], begin: datetime,
             finish: datetime) -> tuple[float, float] | None:
    """The high and low of the bars inside a session window."""
    lo = bisect_left(times, begin)
    hi = bisect_left(times, finish)
    inside = bars[lo:hi]
    if not inside:
        return None
    return max(c.high for c in inside), min(c.low for c in inside)


class SessionFlagRules:
    """One per pair. The engine feeds completed 4 hour bars; the 1 hour bars give the session range."""

    def __init__(self, instrument: str, daily: list[Candle], params: SessionFlagParams | None = None,
                 h1: list[Candle] | None = None):
        self.instrument = instrument
        self.p = params or SessionFlagParams()
        self.daily = sorted((c for c in daily if c.complete), key=lambda c: c.time)
        self.h1 = sorted((c for c in (h1 or []) if c.complete), key=lambda c: c.time)
        self._h1_times = [c.time for c in self.h1]
        self.window: list[Candle] = []
        self.signals: list[Signal] = []

    def _daily_upto(self, when: datetime) -> list[Candle]:
        return [c for c in self.daily if c.time <= when - timedelta(hours=20)]

    def feed(self, bar: Candle) -> Signal | None:
        if not bar.complete:
            return None
        self.window.append(bar)
        if len(self.window) > WINDOW_BARS:
            self.window = self.window[-WINDOW_BARS:]
        if len(self.window) < MIN_BARS:
            return None

        if self.p.session is not None and self.p.session not in feat.active_sessions(bar.time):
            return None  # the flag has to finish inside the session: that is the whole hypothesis

        window = list(self.window)
        trigger = len(window) - 1
        found = detect(window, trigger, "bull", FITTED)
        if found is None or not found.taken:
            return None

        # The previous session is the one that had closed when the pole began.
        earlier = previous_session(window[found.pole_start].time)
        if earlier is None:
            return None
        name, begin, finish = earlier
        bounds = range_of(self.h1, self._h1_times, begin, finish)
        if bounds is None:
            return None
        high, low = bounds
        start_price = window[found.pole_start].open
        if not (start_price <= high < window[found.pole_end].close):
            return None  # the pole has to have closed through that high, not started above it

        daily = self._daily_upto(bar.time)
        if len(daily) < ATR_PERIOD + 2:
            return None
        daily_atr = feat.atr(daily[-60:], ATR_PERIOD) or 0.0
        if daily_atr <= 0:
            return None
        stop = low - STOP_BUFFER_ATR * daily_atr
        if stop >= bar.close:
            return None

        signal = Signal(
            instrument=self.instrument, setup=Setup.FLAG_BREAK, side=Side.LONG, time=bar.time,
            stop=stop, target=0.0,  # the engine places it target_r from the realised entry
            conviction=1.0, daily_atr=daily_atr, counter_trend=False,
            note=(f"broke the {name} range {low:.5f}-{high:.5f}, pole {found.pole_bars} bars "
                  f"{found.pole_atr:.1f} ATR, flag {found.flag_bars} bars"),
            variant=f"session={self.p.session or 'any'};broke={name}",
            target_r=self.p.target_r,
        )
        self.signals.append(signal)
        return signal


def rules_factory(params: SessionFlagParams, h1: dict[str, list[Candle]] | None = None):
    """A factory `run_backtest` can use to build one SessionFlagRules per pair."""
    def make(pair: str, mids: list[Candle]) -> SessionFlagRules:
        return SessionFlagRules(pair, mids, params, (h1 or {}).get(pair))
    return make
