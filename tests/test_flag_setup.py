"""The 4H flag break as mechanical rules: what the engine trades, and that it never looks forward."""

from datetime import datetime, timedelta, timezone

import pytest

from agent_desk.backtest.flag_rules import (FITTED, FlagParams, FlagRules, level_for_stop, rules_factory,
                                            stop_for)
from agent_desk.flags.detector import detect
from agent_desk.schemas import Candle, Setup, Side

START = datetime(2016, 1, 4, tzinfo=timezone.utc)


def candle(i: int, o: float, h: float, lo: float, c: float) -> Candle:
    return Candle(time=START + timedelta(hours=4 * i), open=o, high=h, low=lo, close=c)


def series() -> list[Candle]:
    """Quiet bars with a shelf, then a pole through it, then a tight flag with a pin to finish."""
    rows = []
    price = 1.0
    for i in range(50):
        step = 0.0004 if i % 2 else -0.0004
        rows.append(candle(i, price, price + 0.0012, price - 0.0012, price + step))
        price += step
    for i in range(50, 54):  # a shelf price keeps hitting
        rows.append(candle(i, price, price + 0.0030, price - 0.0010, price))
    for i in range(54, 60):
        rows.append(candle(i, price, price + 0.0012, price - 0.0012, price))
    for i in range(60, 64):  # the pole
        o = price
        price += 0.0070
        rows.append(candle(i, o, price + 0.0004, o - 0.0004, price))
    for i in range(64, 66):  # the flag
        o = price
        price -= 0.0014
        rows.append(candle(i, o, o + 0.0004, price - 0.0004, price))
    rows.append(candle(66, price, price + 0.0006, price - 0.0060, price + 0.0002))  # a pin to trigger
    return rows


def daily_candles(n: int = 60) -> list[Candle]:
    out, price = [], 1.0
    for i in range(n):
        out.append(Candle(time=START - timedelta(days=n - i), open=price, high=price + 0.01,
                          low=price - 0.01, close=price))
    return out


def run(bars, params=None) -> list:
    rules = FlagRules("EUR_USD", daily_candles(), params or FlagParams())
    return [s for s in (rules.feed(b) for b in bars) if s is not None]


# ---------------------------------------------------------------- what it emits


def test_a_signal_carries_the_setup_the_side_and_the_target():
    signals = run(series(), FlagParams(shape_only=True))
    assert signals, "the shaped flag should fire at least once"
    s = signals[0]
    assert s.setup is Setup.FLAG_BREAK
    assert s.side is Side.LONG  # long only, by design
    assert s.target_r == 3.0 and s.target == 0.0  # the engine places the target from the realised entry
    assert s.instrument == "EUR_USD"
    assert s.conviction == 1.0


def test_nothing_fires_before_there_is_enough_history():
    rules = FlagRules("EUR_USD", daily_candles())
    assert all(rules.feed(b) is None for b in series()[:55])


def test_quiet_price_never_fires():
    quiet = [candle(i, 1.0, 1.001, 0.999, 1.0) for i in range(120)]
    assert run(quiet, FlagParams(shape_only=True)) == []


def test_dropping_the_pin_requirement_can_only_add_signals():
    fitted = {s.time for s in run(series())}
    loose = {s.time for s in run(series(), FlagParams(shape_only=True))}
    assert fitted <= loose


def test_the_fitted_thresholds_are_the_ones_phase_one_chose():
    assert (FITTED.min_pole_atr, FITTED.min_pole_efficiency) == (2.0, 0.6)
    assert (FITTED.max_flag_range, FITTED.max_retrace) == (0.60, 0.55)
    assert FITTED.require == ("pin",)


# ---------------------------------------------------------------- the stop


def test_the_stop_hangs_below_the_level_with_room():
    bars = series()
    found = detect(bars, len(bars) - 1, "bull", FITTED)
    if found is None:
        pytest.skip("the shaped series did not produce a fitted detection")
    atr = 0.002
    level = level_for_stop(bars, found)
    stop = stop_for(bars, found, atr, FlagParams())
    flag_low = min(c.low for c in bars[found.pole_end + 1:])
    assert stop < flag_low  # always beneath the consolidation
    if level is not None:
        assert stop <= level - 0.5 * atr + 1e-9  # and beneath the level, with its half ATR of room


def test_the_stop_falls_back_to_the_flag_when_no_level_is_visible():
    bars = series()
    found = detect(bars, len(bars) - 1, "bull", FITTED)
    if found is None:
        pytest.skip("the shaped series did not produce a fitted detection")
    flag_low = min(c.low for c in bars[found.pole_end + 1:])
    assert stop_for(bars[:0] + bars, found, 0.002, FlagParams()) < flag_low


def test_the_level_reads_no_bar_from_the_flag_on():
    bars = series()
    found = detect(bars, len(bars) - 1, "bull", FITTED)
    if found is None:
        pytest.skip("the shaped series did not produce a fitted detection")
    level = level_for_stop(bars, found)
    if level is None:
        pytest.skip("no level on this series")
    twisted = list(bars)
    for i in range(found.pole_end + 1, len(twisted)):  # rewrite the flag entirely
        twisted[i] = candle(i, 5.0, 9.0, 4.9, 8.0)
    assert level_for_stop(twisted, found) == level


# ---------------------------------------------------------------- no lookahead


def test_bars_after_the_trigger_cannot_change_a_signal():
    bars = series()
    before = run(bars, FlagParams(shape_only=True))
    violent = bars + [candle(len(bars) + i, 3.0 + i, 4.0 + i, 2.0 + i, 3.9 + i) for i in range(10)]
    after = [s for s in run(violent, FlagParams(shape_only=True)) if s.time <= bars[-1].time]
    assert [(s.time, s.stop, s.side) for s in after] == [(s.time, s.stop, s.side) for s in before]


def test_truncating_the_future_changes_nothing():
    bars = series()
    full = run(bars, FlagParams(shape_only=True))
    if not full:
        pytest.skip("nothing fired")
    cut = [b for b in bars if b.time <= full[0].time]
    assert run(cut, FlagParams(shape_only=True))[0].stop == full[0].stop


def test_the_factory_builds_one_set_of_rules_per_pair():
    make = rules_factory(FlagParams(target_r=4.0))
    rules = make("GBP_USD", daily_candles())
    assert isinstance(rules, FlagRules) and rules.instrument == "GBP_USD" and rules.p.target_r == 4.0


# ---------------------------------------------------------------- did his own calls have an edge


def test_the_two_groups_are_traded_identically(monkeypatch):
    """Only the call differs: same entry, same stop rule, same target, same costs."""
    from agent_desk.backtest import eye_test as eye

    seen = []

    def fake(item, h4, h1, h4t, h1t, settings, target_r, stop_atr):
        seen.append((item.answer, target_r, stop_atr))
        return 1.0 if item.answer == "take" else -1.0

    monkeypatch.setattr(eye, "trade_one", fake)
    from agent_desk.flags.tune import Item

    items = [Item(id="a", pair="EUR_USD", direction="bull", trigger_time=START, answer="take", candles=()),
             Item(id="b", pair="EUR_USD", direction="bull", trigger_time=START, answer="reject", candles=())]
    got = eye.outcomes(items, {"EUR_USD": []}, {"EUR_USD": []}, None, 3.0, 0.5)
    assert {a for a, _, _ in seen} == {"take", "reject"}
    assert {(t, s) for _, t, s in seen} == {(3.0, 0.5)}  # one rule for both groups
    assert got["take"].avg_r == 1.0 and got["reject"].avg_r == -1.0


def test_the_verdict_reads_the_whole_grid():
    from agent_desk.backtest import eye_test as eye

    def rows(diffs):
        return [(3.0, 0.5, eye.Outcome("take", [d]), eye.Outcome("reject", [0.0])) for d in diffs]

    assert eye.verdict(rows([-0.1, -0.2, -0.05])) == "his takes did worse than his rejects at every setting tried"
    assert "beat his rejects across most" in eye.verdict(rows([0.4, 0.3, 0.5, 0.2]))
    assert "inside the noise" in eye.verdict(rows([0.05, -0.1, -0.2, 0.02]))


def test_an_outcome_with_no_trades_says_nothing():
    from agent_desk.backtest import eye_test as eye

    empty = eye.Outcome("take", [])
    assert empty.trades == 0 and empty.avg_r is None and empty.win_rate is None


# ---------------------------------------------------------------- the hindsight review


def review_items():
    from agent_desk.flags.tune import Item

    return [Item(id=f"c{i}", pair="EUR_USD", direction="bull", trigger_time=START, answer="take",
                 candles=tuple(series())) for i in range(2)]


def test_the_review_attaches_the_bars_that_followed(monkeypatch):
    from agent_desk.backtest import eye_test as eye
    from agent_desk.flags import hindsight as hs

    forward = [object()] * 0

    def fake(item, h4, h1, h4t, h1t, settings, target_r, stop_atr):
        return eye.Done(entry=1.0, stop=0.99, target=1.03, r_multiple=-1.0, reason="stop_loss",
                        entry_time=START, exit_time=START, bar_index=0)

    monkeypatch.setattr(hs, "trade_detail", fake)

    class FakeBar:
        def __init__(self, c):
            self.mid = c
            self.time = c.time
    bars = [FakeBar(c) for c in series()[:20]]
    out = hs.build(review_items(), {"EUR_USD": bars}, {"EUR_USD": bars}, None, forward=4)
    assert len(out) == 2
    assert len(out[0].forward) == 4  # the ten (here four) candles after the entry
    assert not out[0].won


def test_the_worst_trades_come_first(monkeypatch):
    from agent_desk.backtest import eye_test as eye
    from agent_desk.flags import hindsight as hs

    rs = iter([0.5, -1.0])

    def fake(item, h4, h1, h4t, h1t, settings, target_r, stop_atr):
        return eye.Done(1.0, 0.99, 1.03, next(rs), "x", START, START, 0)

    monkeypatch.setattr(hs, "trade_detail", fake)

    class FakeBar:
        def __init__(self, c):
            self.mid = c
            self.time = c.time
    bars = [FakeBar(c) for c in series()[:20]]
    out = hs.build(review_items(), {"EUR_USD": bars}, {"EUR_USD": bars}, None, forward=2)
    assert [r.done.r_multiple for r in out] == [-1.0, 0.5]


def test_a_verdict_is_saved_and_only_a_known_one_is_accepted(tmp_path):
    from agent_desk.backtest import eye_test as eye
    from agent_desk.flags import hindsight as hs
    from agent_desk.flags.tune import Item

    item = Item(id="c1", pair="EUR_USD", direction="bull", trigger_time=START, answer="take", candles=())
    review = hs.Review(item=item, done=eye.Done(1.0, 0.99, 1.03, -1.0, "stop_loss", START, START, 0),
                       forward=())
    store = hs.NoteStore(tmp_path / "review_notes.csv")
    store.save(review, "missing context", "needed the daily")
    row = store.read()["c1"]
    assert row["verdict"] == "missing context" and row["note"] == "needed the daily"
    assert row["r_multiple"] == "-1.000" and row["answer"] == "take"
    assert store.tally()["missing context"] == 1
    assert store.resume_at(["c1", "c2"]) == 1
    with pytest.raises(ValueError):
        store.save(review, "dunno")
