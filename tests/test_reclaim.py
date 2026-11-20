"""Break and reclaim: each step of the pre-registered sequence, and that none of it looks forward."""

from datetime import datetime, timedelta, timezone

import pytest

from agent_desk.backtest.reclaim_rules import (BREAK_ATR, HOLD_MAX, RECLAIM_MAX, ReclaimParams,
                                               ReclaimRules, daily_context, flag_before, is_swing_high,
                                               rules_factory, visits)
from agent_desk.schemas import Candle, Setup, Side

START = datetime(2016, 1, 4, tzinfo=timezone.utc)


def bar(i: int, o: float, h: float, lo: float, c: float) -> Candle:
    return Candle(time=START + timedelta(hours=4 * i), open=o, high=h, low=lo, close=c)


def quiet(n: int, price: float = 1.0, start: int = 0) -> list[Candle]:
    out = []
    for i in range(n):
        step = 0.0006 if i % 2 else -0.0006
        out.append(bar(start + i, price, price + 0.0015, price - 0.0015, price + step))
        price += step
    return out


def daily(n: int = 60, price: float = 1.0) -> list[Candle]:
    return [Candle(time=START - timedelta(days=n - i), open=price, high=price + 0.012,
                   low=price - 0.012, close=price) for i in range(n)]


def sequence(hold: int = 3, reclaim_gap: int = 2, with_manipulation: bool = True) -> list[Candle]:
    """Quiet, a swing high, a close through it, a hold, a pin back through it, then a reclaim."""
    bars = quiet(60)
    i = len(bars)
    bars.append(bar(i, 1.0, 1.0080, 0.9990, 1.0))          # the swing high at 1.0080
    bars += quiet(3, 1.0, i + 1)
    i = len(bars)
    bars.append(bar(i, 1.0, 1.0130, 0.9995, 1.0120))        # the break: closes well above it
    for j in range(hold):                                   # holds above
        bars.append(bar(len(bars), 1.0120, 1.0145, 1.0100, 1.0125))
    if with_manipulation:                                   # the pin sweeping back through 1.0080
        bars.append(bar(len(bars), 1.0120, 1.0128, 1.0040, 1.0118))
    for j in range(reclaim_gap - 1):
        bars.append(bar(len(bars), 1.0118, 1.0130, 1.0110, 1.0120))
    bars.append(bar(len(bars), 1.0120, 1.0200, 1.0115, 1.0190))  # reclaims the post break high
    return bars


def run(bars, params=None, h1=None):
    rules = ReclaimRules("EUR_USD", daily(), params or ReclaimParams(), h1)
    return [s for s in (rules.feed(b) for b in bars) if s is not None]


# ---------------------------------------------------------------- the pieces


def test_a_swing_high_needs_bars_either_side():
    bars = [bar(0, 1, 1.01, 0.99, 1), bar(1, 1, 1.02, 0.99, 1), bar(2, 1, 1.05, 0.99, 1),
            bar(3, 1, 1.03, 0.99, 1), bar(4, 1, 1.02, 0.99, 1)]
    assert is_swing_high(bars, 2)
    assert not is_swing_high(bars, 1)
    assert not is_swing_high(bars, 0)  # nothing before it
    assert not is_swing_high(bars, 4)  # nothing after it, so unconfirmed


def test_a_visit_is_counted_once_however_long_price_loiters():
    bars = [bar(0, 1, 1.00, 0.98, 1), bar(1, 1, 1.00, 0.98, 1),  # two bars touching 0.99
            bar(2, 1, 0.90, 0.88, 0.9), bar(3, 1, 1.00, 0.98, 1)]  # away, then back
    assert visits(bars, 0.99, 4, 0.0, skip=-1) == 2


def test_the_daily_context_names_what_it_sees():
    base = daily(10)
    pin = base[:-1] + [Candle(time=START, open=1.0, high=1.002, low=0.98, close=1.0015)]
    assert daily_context(pin) == "pin"
    assert daily_context(daily(3)) == "none"  # not enough history to say anything


def test_a_flag_is_shallow_or_it_is_not_a_flag():
    leg_low, leg_high = 1.0, 1.03
    shallow = [Candle(time=START, open=1.028, high=1.030, low=1.027, close=1.029) for _ in range(4)]
    assert flag_before(shallow, leg_low, leg_high)
    deep = [Candle(time=START, open=1.012, high=1.014, low=1.010, close=1.011) for _ in range(4)]
    assert not flag_before(deep, leg_low, leg_high)  # gave back more than a third
    assert not flag_before(shallow, 1.03, 1.03)  # no leg at all


# ---------------------------------------------------------------- the sequence


def test_the_whole_sequence_fires_once():
    signals = run(sequence())
    assert len(signals) == 1
    s = signals[0]
    assert s.setup is Setup.BREAK_AND_RECLAIM and s.side is Side.LONG
    assert s.target_r == 3.0 and s.target == 0.0
    assert "reclaimed in" in s.note and "flag=" in s.variant


def test_no_manipulation_means_no_trade():
    assert run(sequence(with_manipulation=False)) == []


def test_a_close_back_below_the_level_voids_it():
    bars = sequence(hold=2)
    bars.insert(len(bars) - 2, bar(len(bars), 1.0100, 1.0110, 1.0000, 1.0010))  # closes under 1.0080
    assert run(bars) == []


def test_the_hold_cannot_drag_on():
    assert run(sequence(hold=2)), "a short hold should fire"
    assert run(sequence(hold=HOLD_MAX + 3)) == []


def test_the_reclaim_cannot_drag_on():
    assert run(sequence(reclaim_gap=2)), "a quick reclaim should fire"
    assert run(sequence(reclaim_gap=RECLAIM_MAX + 3)) == []


def test_quiet_price_never_fires():
    assert run(quiet(200)) == []


def test_asking_for_two_rejections_only_removes_trades():
    one = run(sequence(), ReclaimParams(min_rejections=1))
    two = run(sequence(), ReclaimParams(min_rejections=2))
    assert len(one) >= len(two)


def test_requiring_the_flag_only_removes_trades():
    assert run(sequence(), ReclaimParams(require_flag=True)) == []  # no 1H bars were supplied


def test_the_stop_sits_under_the_signal_day_and_inside_the_risk_rule():
    s = run(sequence())[0]
    assert s.stop < 1.0040  # under the manipulation, which is the point of it
    assert s.daily_atr > 0  # and the risk engine has an ATR to check it against


# ---------------------------------------------------------------- no lookahead


def test_bars_after_the_trigger_cannot_change_the_signal():
    bars = sequence()
    before = run(bars)
    violent = bars + [bar(len(bars) + i, 3.0 + i, 4.0 + i, 2.0 + i, 3.9 + i) for i in range(10)]
    after = [s for s in run(violent) if s.time <= bars[-1].time]
    assert [(s.time, s.stop) for s in after] == [(s.time, s.stop) for s in before]


def test_truncating_the_future_changes_nothing():
    bars = sequence()
    full = run(bars)
    cut = [b for b in bars if b.time <= full[0].time]
    assert [(s.time, s.stop) for s in run(cut)] == [(s.time, s.stop) for s in full]


def test_the_level_is_confirmed_before_the_break_that_uses_it():
    """A swing high is invisible until two more bars close, so it cannot be broken on the bar it forms."""
    bars = sequence()
    signals = run(bars)
    assert signals, "the shaped sequence should fire"
    assert float(signals[0].note.split()[1].rstrip(",")) == pytest.approx(1.0080, abs=1e-6)


def test_the_factory_builds_one_set_of_rules_per_pair():
    make = rules_factory(ReclaimParams(target_r=4.0), {"GBP_USD": quiet(5)})
    rules = make("GBP_USD", daily())
    assert isinstance(rules, ReclaimRules) and rules.instrument == "GBP_USD"
    assert rules.p.target_r == 4.0 and len(rules.h1) == 5


def test_the_break_must_be_a_close_not_a_wick():
    bars = quiet(60)
    bars.append(bar(len(bars), 1.0, 1.0080, 0.9990, 1.0))        # the swing high
    bars += quiet(3, 1.0, len(bars))
    bars.append(bar(len(bars), 1.0, 1.0150, 0.9995, 1.0070))     # wicks well through it, closes under
    bars += quiet(8, 1.0070, len(bars))
    assert run(bars) == []
    assert BREAK_ATR > 0  # and the margin a real break has to clear is not zero
