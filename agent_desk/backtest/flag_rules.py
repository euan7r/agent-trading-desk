"""The 4H flag break, frozen from the calibration, as mechanical rules for the engine.

The thresholds are not invented here and are not tuned here. They are the ones the phase 1
calibration picked by fitting Euan's 500 bull answers: tuned on 2014 to 2018 and scored once
on 2018 to 2020, where they reached a correlation of +0.16 with his eye at 64% precision
against a 39% base rate. They take about one candidate in fourteen, so this is a thin setup.

Two consequences of that history, both of which the report has to say out loud:

* **2014 to 2020 is contaminated.** Euan labelled those years and the thresholds were chosen
  on them. The P&L there is in sample however the trades come out, and the first honest read
  is 2021 to 2023.
* **The level is a risk anchor, not a filter.** The calibration showed the detector cannot
  tell the levels Euan means from the dozens of other pivots on a chart, so nothing here gates
  a trade on finding one. It only uses the nearest broken level under the flag to place the
  stop, with half an ATR of room beneath it, which is what a loose level can be trusted with.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from agent_desk import features as feat
from agent_desk.backtest.rules import Signal
from agent_desk.features import swing_points
from agent_desk.flags.candidates import atr_series
from agent_desk.flags.detector import SWING_SIDE_BARS, Detection, Params, detect
from agent_desk.schemas import Candle, Setup, Side

WINDOW_BARS = 80  # the detector was fitted on windows of this length; it reads no further back
MIN_BARS = 60  # enough for the ATR and for pivots to exist
ATR_PERIOD = 14
DAILY_ATR_PERIOD = 14
STOP_ATR = 0.5  # how far below the level the stop sits, in 4 hour ATRs

# What phase 1 chose. Changing these is retuning, and retuning needs the labels, not the P&L.
FITTED = Params(min_pole_atr=2.0, min_pole_efficiency=0.6, max_flag_range=0.60, max_retrace=0.55,
                require=("pin",))


@dataclass(frozen=True)
class FlagParams:
    """Only the trade mechanics. The detection thresholds are `FITTED` and are not tuned here."""

    target_r: float = 3.0
    stop_atr: float = STOP_ATR
    max_hold_days: int | None = None
    shape_only: bool = False  # drop the pin requirement: the pre-registered sensitivity check


def level_for_stop(window: list[Candle], found: Detection) -> float | None:
    """The highest already broken level the flag is sitting over, which is where the stop hangs from.

    Euan's own description of what he marks, and the calibration put his picks a median of
    0.2 ATR under the flag's low. Only bars before the flag are read.
    """
    flag_start = found.pole_end + 1
    if flag_start >= len(window):
        return None
    flag_low = min(c.low for c in window[flag_start:])
    flag_high = max(c.high for c in window[flag_start:])
    before = window[:flag_start]
    if len(before) < 2 * SWING_SIDE_BARS + 1:
        return None
    if found.direction == "bull":
        cleared = [s.price for s in swing_points(before, SWING_SIDE_BARS, SWING_SIDE_BARS)
                   if s.kind == "high" and s.price <= flag_low]
        return max(cleared) if cleared else None
    cleared = [s.price for s in swing_points(before, SWING_SIDE_BARS, SWING_SIDE_BARS)
               if s.kind == "low" and s.price >= flag_high]
    return min(cleared) if cleared else None


def stop_for(window: list[Candle], found: Detection, atr: float, params: FlagParams) -> float:
    """Below the broken level with room, or below the flag itself when no level is visible."""
    flag_start = found.pole_end + 1
    room = params.stop_atr * atr
    level = level_for_stop(window, found)
    if found.direction == "bull":
        floor = min(c.low for c in window[flag_start:])
        base = min(level, floor) if level is not None else floor
        return base - room
    ceiling = max(c.high for c in window[flag_start:])
    base = max(level, ceiling) if level is not None else ceiling
    return base + room


class FlagRules:
    """One per pair. The engine feeds 4 hour bars in order; this reads the last 80 and nothing after.

    A signal is emitted at the close of a bar that completes the flag, so the engine enters on the
    next bar's open, at the ask, with slippage, exactly as the other studies do.
    """

    def __init__(self, instrument: str, daily: list[Candle], params: FlagParams | None = None):
        self.instrument = instrument
        self.p = params or FlagParams()
        self.daily = sorted((c for c in daily if c.complete), key=lambda c: c.time)
        self._daily_times = [c.time for c in self.daily]
        self.window: list[Candle] = []
        self.signals: list[Signal] = []
        self.detector = Params(min_pole_atr=FITTED.min_pole_atr, min_pole_efficiency=FITTED.min_pole_efficiency,
                               max_flag_range=FITTED.max_flag_range, max_retrace=FITTED.max_retrace,
                               require=() if self.p.shape_only else FITTED.require)

    def _daily_atr(self, when: datetime) -> float:
        """ATR of the daily candles that had already closed, for the risk engine's maximum stop check."""
        closed = [c for c in self.daily if c.time <= when]
        if len(closed) < DAILY_ATR_PERIOD + 1:
            return 0.0
        return feat.atr(closed[-(DAILY_ATR_PERIOD + 40):], DAILY_ATR_PERIOD) or 0.0

    def feed(self, bar: Candle) -> Signal | None:
        if not bar.complete:
            return None
        self.window.append(bar)
        if len(self.window) > WINDOW_BARS:
            self.window = self.window[-WINDOW_BARS:]
        if len(self.window) < MIN_BARS:
            return None

        window = list(self.window)
        trigger = len(window) - 1
        found = detect(window, trigger, "bull", self.detector)
        if found is None or not found.taken:
            return None

        atrs = atr_series(window)
        atr = atrs[trigger] or 0.0
        if atr <= 0:
            return None
        stop = stop_for(window, found, atr, self.p)
        if stop >= bar.close:
            return None

        signal = Signal(
            instrument=self.instrument, setup=Setup.FLAG_BREAK, side=Side.LONG, time=bar.time,
            stop=stop, target=0.0,  # the engine places it target_r from the realised entry
            conviction=1.0,  # this study does not scale size by conviction
            daily_atr=self._daily_atr(bar.time), counter_trend=False,
            note=(f"pole {found.pole_bars} bars {found.pole_atr:.1f} ATR, flag {found.flag_bars} bars, "
                  f"retrace {found.retrace:.2f}"),
            variant="shape only" if self.p.shape_only else "fitted",
            target_r=self.p.target_r, max_hold_days=self.p.max_hold_days,
        )
        self.signals.append(signal)
        return signal


def rules_factory(params: FlagParams):
    """A factory `run_backtest` can use to build one FlagRules per pair."""
    def make(pair: str, mids: list[Candle]) -> FlagRules:
        return FlagRules(pair, mids, params)
    return make
