"""The New York session flag: session windows, the previous session's range, and no lookahead."""

from datetime import date, datetime, timedelta, timezone

import pytest

from agent_desk.backtest.session_flag_rules import (SessionFlagParams, SessionFlagRules, previous_session,
                                                    range_of, rules_factory, session_bounds)
from agent_desk.schemas import Candle

UTC = timezone.utc


def candle(when: datetime, o: float, h: float, lo: float, c: float) -> Candle:
    return Candle(time=when, open=o, high=h, low=lo, close=c)


# ---------------------------------------------------------------- session windows


def test_a_session_window_lands_where_the_clock_says():
    begin, finish = session_bounds("new_york", date(2021, 6, 15))  # summer, so New York is UTC-4
    assert begin == datetime(2021, 6, 15, 12, 0, tzinfo=UTC)
    assert finish == datetime(2021, 6, 15, 21, 0, tzinfo=UTC)

    winter_begin, winter_finish = session_bounds("new_york", date(2021, 1, 15))  # UTC-5
    assert winter_begin == datetime(2021, 1, 15, 13, 0, tzinfo=UTC)
    assert winter_finish == datetime(2021, 1, 15, 22, 0, tzinfo=UTC)


def test_the_previous_session_is_one_that_has_already_closed():
    when = datetime(2021, 6, 16, 13, 0, tzinfo=UTC)  # during New York on the 16th
    name, begin, finish = previous_session(when)
    assert finish <= when  # never a session still open, and never one in the future
    assert name in ("new_york", "london", "tokyo")


def test_the_previous_session_skips_the_weekend():
    monday = datetime(2021, 6, 14, 9, 0, tzinfo=UTC)  # Monday morning
    name, begin, finish = previous_session(monday)
    assert finish.weekday() < 5  # Friday's session, not Saturday's
    assert finish <= monday


def test_a_session_range_reads_only_bars_inside_it():
    begin = datetime(2021, 6, 15, 12, 0, tzinfo=UTC)
    finish = datetime(2021, 6, 15, 21, 0, tzinfo=UTC)
    bars = [candle(begin - timedelta(hours=1), 1, 9.0, 0.1, 1),  # before: must be ignored
            candle(begin, 1, 1.20, 0.90, 1),
            candle(begin + timedelta(hours=3), 1, 1.30, 0.95, 1),
            candle(finish, 1, 9.0, 0.1, 1)]  # after: must be ignored
    high, low = range_of(bars, [b.time for b in bars], begin, finish)
    assert high == 1.30 and low == 0.90
    empty = finish + timedelta(days=2)  # a window with no bars in it at all
    assert range_of(bars, [b.time for b in bars], empty, empty + timedelta(hours=1)) is None


# ---------------------------------------------------------------- the rules


def series(start: datetime, n: int = 90) -> list[Candle]:
    """Quiet 4 hour bars, then a pole and a tight flag with a pin to trigger."""
    out, price = [], 1.0
    for i in range(n - 8):
        step = 0.0006 if i % 2 else -0.0006
        out.append(candle(start + timedelta(hours=4 * i), price, price + 0.0015, price - 0.0015,
                          price + step))
        price += step
    for i in range(4):
        o = price
        price += 0.0075
        out.append(candle(start + timedelta(hours=4 * (n - 8 + i)), o, price + 0.0005, o - 0.0005, price))
    for i in range(3):
        o = price
        price -= 0.0012
        out.append(candle(start + timedelta(hours=4 * (n - 4 + i)), o, o + 0.0004, price - 0.0004, price))
    last = out[-1]
    out[-1] = candle(last.time, last.open, last.open + 0.0006, last.open - 0.0070, last.open + 0.0002)
    return out


def daily_candles(start: datetime, n: int = 60) -> list[Candle]:
    return [candle(start - timedelta(days=n - i), 1.0, 1.01, 0.99, 1.0) for i in range(n)]


def run(bars, params, h1=None):
    rules = SessionFlagRules("EUR_USD", daily_candles(bars[0].time), params, h1 or bars)
    return [s for s in (rules.feed(b) for b in bars) if s is not None]


def test_without_1h_bars_there_is_no_session_range_and_so_no_trade():
    bars = series(datetime(2021, 3, 1, 1, 0, tzinfo=UTC))
    assert run(bars, SessionFlagParams(session=None), h1=[]) == []


def test_the_session_filter_only_removes_trades():
    bars = series(datetime(2021, 3, 1, 1, 0, tzinfo=UTC))
    anywhere = {s.time for s in run(bars, SessionFlagParams(session=None))}
    in_ny = {s.time for s in run(bars, SessionFlagParams(session="new_york"))}
    in_london = {s.time for s in run(bars, SessionFlagParams(session="london"))}
    assert in_ny <= anywhere and in_london <= anywhere


def test_every_signal_lands_inside_the_session_it_asked_for():
    from agent_desk import features as feat

    bars = series(datetime(2021, 3, 1, 1, 0, tzinfo=UTC))
    for signal in run(bars, SessionFlagParams(session="new_york")):
        assert "new_york" in feat.active_sessions(signal.time)


def test_quiet_price_never_fires():
    start = datetime(2021, 3, 1, 1, 0, tzinfo=UTC)
    bars = [candle(start + timedelta(hours=4 * i), 1.0, 1.001, 0.999, 1.0) for i in range(120)]
    assert run(bars, SessionFlagParams(session=None)) == []


def test_bars_after_the_trigger_cannot_change_a_signal():
    bars = series(datetime(2021, 3, 1, 1, 0, tzinfo=UTC))
    before = run(bars, SessionFlagParams(session=None))
    future = [candle(bars[-1].time + timedelta(hours=4 * (i + 1)), 3.0 + i, 4.0 + i, 2.0 + i, 3.9 + i)
              for i in range(10)]
    after = [s for s in run(bars + future, SessionFlagParams(session=None)) if s.time <= bars[-1].time]
    assert [(s.time, s.stop) for s in after] == [(s.time, s.stop) for s in before]


def test_the_factory_builds_one_set_of_rules_per_pair():
    start = datetime(2021, 3, 1, 1, 0, tzinfo=UTC)
    make = rules_factory(SessionFlagParams(target_r=4.0), {"GBP_USD": series(start, 70)})
    rules = make("GBP_USD", daily_candles(start))
    assert isinstance(rules, SessionFlagRules)
    assert rules.instrument == "GBP_USD" and rules.p.target_r == 4.0 and rules.h1


def test_the_spec_is_on_disk_and_names_new_york():
    from agent_desk.config import PROJECT_ROOT

    spec = (PROJECT_ROOT / "config" / "setup_ny_session_flag.md").read_text(encoding="utf-8")
    assert "New York" in spec and "holdout" in spec
    assert "2024" in spec  # the sealed years are named in it
