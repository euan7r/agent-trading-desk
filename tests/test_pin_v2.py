"""The simple pin bar study: the pin definition, each variant filter, no lookahead, and the statistics."""

import random
import statistics
from datetime import datetime, timedelta, timezone

import pytest

from agent_desk.backtest import engine as eng
from agent_desk.backtest import pin_rules as pr
from agent_desk.backtest import significance as sig
from agent_desk.backtest.pin_report import PERIODS, PRIMARY, TARGETS, spreads_at_daily_close
from agent_desk.config import Settings
from agent_desk.schemas import Candle, Setup, Side
from tests.test_backtest_engine import bar, rollup, synthetic

UTC = timezone.utc
T0 = datetime(2015, 1, 5, 22, tzinfo=UTC)  # a daily close boundary


def day(o, h, l, c, i=0, complete=True):
    return Candle(time=T0 + timedelta(days=i), open=o, high=h, low=l, close=c, complete=complete)


# ---------------------------------------------------------------- the pin definition


def test_bullish_pin_needs_a_long_lower_wick_and_a_close_in_the_top_third():
    # range 1.00 to 1.10; lower wick 0.08 (0.8 of the range); close 1.095, inside the top third
    p = pr.pin_bar(day(1.09, 1.10, 1.00, 1.095))
    assert p is not None and p.direction is Side.LONG and p.extreme == 1.00
    assert p.wick_ratio == pytest.approx(0.9) and p.close == 1.095
    # exactly 2/3 and exactly on the third boundary both count
    assert pr.pin_bar(day(1.0667, 1.10, 1.00, 1.0667)) is not None
    # a long wick but a close in the middle is not a pin
    assert pr.pin_bar(day(1.06, 1.10, 1.00, 1.06)) is None
    # a wick under 2/3 is not a pin however good the close (here the lower wick is 0.4 of the range)
    assert pr.pin_bar(day(1.04, 1.10, 1.00, 1.099)) is None


def test_bearish_pin_is_the_mirror():
    p = pr.pin_bar(day(1.01, 1.10, 1.00, 1.005))
    assert p is not None and p.direction is Side.SHORT and p.extreme == 1.10
    assert pr.pin_bar(day(1.04, 1.10, 1.00, 1.04)) is None  # close not in the bottom third


def test_degenerate_candles_are_not_pins():
    assert pr.pin_bar(day(1.0, 1.0, 1.0, 1.0)) is None            # no range
    assert pr.pin_bar(day(1.0, 1.10, 1.00, 1.05)) is None          # doji in the middle
    assert pr.pin_bar(day(1.001, 1.10, 1.00, 1.099)) is None       # full bodied candle, no wick
    # a custom ratio is honoured
    assert pr.pin_bar(day(1.055, 1.10, 1.00, 1.098), wick_ratio=0.5) is not None


# ---------------------------------------------------------------- swing levels


def test_swing_levels_need_confirmation_from_both_sides():
    # a V with its low at index 4
    lows = [1.05, 1.04, 1.03, 1.02, 1.00, 1.02, 1.03, 1.04, 1.05]
    bars = [day(x, x + 0.01, x, x, i) for i, x in enumerate(lows)]
    assert pr.swing_levels(bars, "low") == [1.00]
    assert pr.swing_levels(bars, "high") == []
    highs = [day(x, x, x - 0.01, x, i) for i, x in enumerate([1.0, 1.01, 1.02, 1.03, 1.05, 1.03, 1.02, 1.01, 1.0])]
    assert pr.swing_levels(highs, "high") == [1.05]


def test_a_swing_is_invisible_until_three_more_candles_have_closed():
    lows = [1.05, 1.04, 1.03, 1.02, 1.00, 1.02, 1.03, 1.04]
    bars = [day(x, x + 0.01, x, x, i) for i, x in enumerate(lows)]
    # with only one or two candles after the low, nothing is confirmed
    assert pr.swing_levels(bars[:6], "low") == [] and pr.swing_levels(bars[:7], "low") == []
    assert pr.swing_levels(bars[:8], "low") == [1.00]
    # and the result never depends on candles that have not closed: truncating later bars changes nothing
    assert pr.swing_levels(bars, "low") == pr.swing_levels(bars[:8], "low")


# ---------------------------------------------------------------- the variant filters


def history_with_pin(pin_candle: Candle, before: list[Candle]) -> list[Candle]:
    return before + [pin_candle]


def flat_days(n, price=1.05, start=0):
    return [day(price, price + 0.002, price - 0.002, price, i + start) for i in range(n)]


def test_variant_a_takes_every_pin():
    pin = day(1.09, 1.10, 1.00, 1.095, 60)
    assert pr.passes("A", pr.pin_bar(pin), history_with_pin(pin, flat_days(60)), pr.PinParams())


def test_variant_b_needs_a_sweep_of_the_previous_day_and_a_close_back_inside():
    prev = day(1.03, 1.06, 1.02, 1.05, 59)
    swept = day(1.045, 1.055, 1.00, 1.052, 60)        # low 1.00 under prev low 1.02, close 1.052 back inside
    assert pr.pin_bar(swept) is not None
    assert pr.passes("B", pr.pin_bar(swept), flat_days(59) + [prev, swept], pr.PinParams())
    # same shape but the low never reached the previous day's low
    inside = day(1.055, 1.065, 1.025, 1.062, 60)
    assert not pr.passes("B", pr.pin_bar(inside), flat_days(59) + [prev, inside], pr.PinParams())
    # swept but closed below the previous low: the sweep did not fail
    stayed = day(1.012, 1.018, 0.99, 1.016, 60)
    assert not pr.passes("B", pr.pin_bar(stayed), flat_days(59) + [prev, stayed], pr.PinParams())
    # a bearish pin mirrors
    up = day(1.055, 1.10, 1.045, 1.05, 60)
    assert pr.pin_bar(up).direction is Side.SHORT
    assert pr.passes("B", pr.pin_bar(up), flat_days(59) + [prev, up], pr.PinParams())


def test_variant_c_follows_the_ema50_slope():
    rising = [day(1.0 + 0.002 * i, 1.0 + 0.002 * i + 0.001, 1.0 + 0.002 * i - 0.001, 1.0 + 0.002 * i, i) for i in range(70)]
    pin_up = day(1.2, 1.21, 1.11, 1.205, 70)
    assert pr.pin_bar(pin_up).direction is Side.LONG
    assert pr.passes("C", pr.pin_bar(pin_up), rising + [pin_up], pr.PinParams())
    pin_down = day(1.15, 1.25, 1.14, 1.145, 70)
    assert pr.pin_bar(pin_down).direction is Side.SHORT
    assert not pr.passes("C", pr.pin_bar(pin_down), rising + [pin_down], pr.PinParams())
    # too little history to measure a slope means no trade
    assert not pr.passes("C", pr.pin_bar(pin_up), rising[:40] + [pin_up], pr.PinParams())


def test_variant_d_needs_the_wick_to_reach_a_confirmed_swing_level():
    base = flat_days(50, 1.05)
    dip = [day(1.05, 1.052, 1.048, 1.05, 50), day(1.048, 1.05, 1.044, 1.046, 51), day(1.046, 1.047, 1.040, 1.042, 52),
           day(1.042, 1.043, 1.000, 1.002, 53),                                   # the swing low at 1.000
           day(1.003, 1.012, 1.002, 1.010, 54), day(1.010, 1.020, 1.008, 1.018, 55), day(1.018, 1.030, 1.016, 1.028, 56)]
    history = base + dip + flat_days(3, 1.03, 57)
    assert pr.swing_levels(history[-pr.SWING_LOOKBACK - 1:-1], "low") == [1.000]

    at_level = day(1.030, 1.034, 1.001, 1.033, 60)   # wick back to 1.001, closes above the level
    assert pr.passes("D", pr.pin_bar(at_level), history + [at_level], pr.PinParams())
    far = day(1.030, 1.034, 1.020, 1.033, 60)        # a pin, but nowhere near the swing low
    assert pr.pin_bar(far) is not None and not pr.passes("D", pr.pin_bar(far), history + [far], pr.PinParams())
    through = day(1.030, 1.034, 0.995, 1.033, 60)    # through the level and back above it: still counts
    assert pr.passes("D", pr.pin_bar(through), history + [through], pr.PinParams())
    below = day(0.999, 1.0, 0.97, 0.9985, 60)        # closed below the level, so it did not hold
    assert pr.pin_bar(below) is not None and not pr.passes("D", pr.pin_bar(below), history + [below], pr.PinParams())


def test_variant_d_ignores_a_swing_that_is_not_confirmed_yet():
    """A low three days ago cannot be a level: its confirmation candles have not closed."""
    base = flat_days(55, 1.05)
    fresh_low = day(1.045, 1.047, 1.000, 1.004, 55)
    after = [day(1.005, 1.02, 1.004, 1.018, 56), day(1.018, 1.03, 1.016, 1.028, 57)]
    pin = day(1.030, 1.034, 1.001, 1.033, 58)
    history = base + [fresh_low] + after + [pin]
    assert not pr.passes("D", pr.pin_bar(pin), history, pr.PinParams())   # only two candles after the low
    later = history[:-1] + [day(1.028, 1.032, 1.026, 1.030, 58), pin.model_copy(update={"time": T0 + timedelta(days=59)})]
    assert pr.passes("D", pr.pin_bar(later[-1]), later, pr.PinParams())   # now the low is confirmed


# ---------------------------------------------------------------- the rules object


@pytest.fixture(scope="module")
def market():
    d, h4, h1 = synthetic(days=500, seed=11)
    g = synthetic(days=500, seed=5)
    return {"EUR_USD": d, "GBP_USD": g[0]}, {"EUR_USD": h4, "GBP_USD": g[1]}, {"EUR_USD": h1, "GBP_USD": g[2]}


def test_rules_emit_one_signal_per_qualifying_daily_pin(market):
    daily = [b.mid for b in market[0]["EUR_USD"]]
    h4 = [b.mid for b in market[1]["EUR_USD"]]
    rules = pr.SimplePinRules("EUR_USD", daily, "A", pr.PinParams(target_r=4.0, max_hold_days=20))
    for b in h4:
        rules.feed(b)
    assert rules.signals
    for s in rules.signals:
        assert s.setup is Setup.PIN_BAR_SIMPLE and s.variant == "A" and s.entry_session == "london"
        assert s.target_r == 4.0 and s.max_hold_days == 20 and s.conviction == 1.0
    # one signal per daily candle at most
    assert len({s.note for s in rules.signals}) == len(rules.signals)
    # filters only ever remove signals
    counts = {}
    for v in pr.VARIANTS:
        r = pr.SimplePinRules("EUR_USD", daily, v, pr.PinParams())
        for b in h4:
            r.feed(b)
        counts[v] = len(r.signals)
    assert counts["A"] >= counts["B"] and counts["A"] >= counts["C"] and counts["A"] >= counts["D"]


def test_the_stop_sits_beyond_the_wick_by_the_spread():
    daily = flat_days(60) + [day(1.09, 1.10, 1.00, 1.095, 60)]
    spreads = {daily[-1].time: 0.0002}
    rules = pr.SimplePinRules("EUR_USD", daily, "A", pr.PinParams(), spreads)
    s = rules.feed(Candle(time=daily[-1].time + timedelta(hours=22), open=1.09, high=1.09, low=1.09, close=1.09))
    assert s is not None and s.stop == pytest.approx(1.00 - 0.0002) and s.side is Side.LONG
    short_daily = flat_days(60) + [day(1.01, 1.10, 1.00, 1.005, 60)]
    r2 = pr.SimplePinRules("EUR_USD", short_daily, "A", pr.PinParams(), {short_daily[-1].time: 0.0002})
    s2 = r2.feed(Candle(time=short_daily[-1].time + timedelta(hours=22), open=1.01, high=1.01, low=1.01, close=1.01))
    assert s2.stop == pytest.approx(1.10 + 0.0002)


def test_no_lookahead_future_bars_never_change_past_pin_signals(market):
    """The same test the stage A rules pass, applied to the new rules: twist the future, the past must not move."""
    daily, h4 = market[0]["EUR_USD"], market[1]["EUR_USD"]
    d_mid, h4_mid = [b.mid for b in daily], [b.mid for b in h4]
    for variant in pr.VARIANTS:
        base = pr.SimplePinRules("EUR_USD", d_mid, variant, pr.PinParams())
        for b in h4_mid:
            base.feed(b)
        cut = h4_mid[len(h4_mid) * 2 // 3].time
        rng = random.Random(4)
        twisted_h4 = [b if b.time <= cut else b.model_copy(update={"high": b.high + 0.07, "low": b.low - 0.07, "close": b.close - 0.04})
                      for b in h4_mid]
        twisted_d = [c if c.time + timedelta(hours=20) <= cut else
                     c.model_copy(update={"high": c.high + 0.12, "low": c.low - 0.12, "close": c.close + rng.uniform(-0.05, 0.05)})
                     for c in d_mid]
        other = pr.SimplePinRules("EUR_USD", twisted_d, variant, pr.PinParams())
        for b in twisted_h4:
            other.feed(b)
        before = [s for s in base.signals if s.time <= cut]
        assert before, variant
        assert [s for s in other.signals if s.time <= cut] == before, variant
        # truncating the data entirely gives the same past signals
        short = pr.SimplePinRules("EUR_USD", [c for c in d_mid if c.time + timedelta(hours=20) <= cut], variant, pr.PinParams())
        for b in h4_mid:
            if b.time <= cut:
                short.feed(b)
        assert short.signals == before, variant


# ---------------------------------------------------------------- engine support


def test_fixed_r_target_is_placed_from_the_real_fill_and_london_only(market):
    s = Settings()
    daily, h4, h1 = market
    spreads = spreads_at_daily_close(daily)
    res = eng.run_backtest(s, daily, h4, h1, ["EUR_USD"], rules_factory=pr.rules_factory("A", pr.PinParams(target_r=4.0), spreads))
    assert res.trades
    for t in res.trades:
        assert t.variant == "A" and t.setup is Setup.PIN_BAR_SIMPLE
        assert abs(t.target - t.entry) == pytest.approx(4.0 * abs(t.entry - t.stop))
        assert eng.london_open(t.entry_time)
        if t.reason == "take_profit":
            assert t.r_multiple == pytest.approx(4.0, abs=0.01)


def test_the_time_stop_closes_at_the_market(market):
    s = Settings()
    daily, h4, h1 = market
    spreads = spreads_at_daily_close(daily)
    free = eng.run_backtest(s, daily, h4, h1, ["EUR_USD"], rules_factory=pr.rules_factory("A", pr.PinParams(target_r=4.0), spreads))
    held = eng.run_backtest(s, daily, h4, h1, ["EUR_USD"], rules_factory=pr.rules_factory("A", pr.PinParams(target_r=4.0, max_hold_days=20), spreads))
    timed = [t for t in held.trades if t.reason == "time_stop"]
    assert timed, "a 20 day cap should close some trades early"
    for t in timed:
        assert -1.0 < t.r_multiple < 4.0  # closed at the market, so between the stop and the target
        assert (t.exit_time - t.entry_time).days <= 32  # 20 trading days is about a month of calendar days
    assert {t.reason for t in free.trades} <= {"stop_loss", "take_profit", "end_of_data"}


def test_resolve_exit_honours_a_deadline():
    t = T0
    h1 = [bar(t + timedelta(hours=i), 1.10, 1.1005, 1.0995, 1.10) for i in range(5)]
    j, px, why = eng.resolve_exit(Side.LONG, 1.09, 1.12, h1, 0, 0.0, deadline=t + timedelta(hours=3))
    assert (j, why) == (3, "time_stop") and px == pytest.approx(h1[3].bid[3])
    j, px, why = eng.resolve_exit(Side.SHORT, 1.11, 1.08, h1, 0, 0.0, deadline=t + timedelta(hours=2))
    assert (j, why) == (2, "time_stop") and px == pytest.approx(h1[2].ask[3])
    # a stop before the deadline still wins
    h1[1] = bar(t + timedelta(hours=1), 1.10, 1.1005, 1.0800, 1.09)
    assert eng.resolve_exit(Side.LONG, 1.09, 1.12, h1, 0, 0.0, deadline=t + timedelta(hours=3))[2] == "stop_loss"


# ---------------------------------------------------------------- statistics


def test_standard_error_t_stat_and_bootstrap():
    values = [4.0, -1.0, -1.0, -1.0, 4.0, -1.0, -1.0, -1.0, -1.0, -1.0, 4.0, -1.0]
    se = sig.standard_error(values)
    assert se == pytest.approx(statistics.stdev(values) / len(values) ** 0.5)
    assert sig.t_stat(values) == pytest.approx(statistics.mean(values) / se)
    lo, hi = sig.bootstrap_ci(values, runs=2000, seed=1)
    assert lo < statistics.mean(values) < hi
    assert sig.bootstrap_ci([1.0], runs=100) is None and sig.standard_error([1.0]) is None
    assert sig.t_stat([2.0, 2.0, 2.0]) is None  # no spread at all


def test_breakeven_win_rate_matches_the_payoff():
    # winners of exactly +4R and losers of exactly -1R need 1/5 of trades to win
    assert sig.breakeven_win_rate([4.0, -1.0, -1.0, -1.0, -1.0]) == pytest.approx(0.2)
    assert sig.breakeven_win_rate([2.0, -1.0]) == pytest.approx(1 / 3)
    assert sig.breakeven_win_rate([1.0, 1.0]) is None  # never lost, so there is no bar to clear


def test_assess_flags_noise_and_signal():
    rng = random.Random(2)
    noise = [4.0 if rng.random() < 0.2 else -1.0 for _ in range(200)]   # exactly breakeven in expectation
    strong = [4.0 if rng.random() < 0.6 else -1.0 for _ in range(200)]
    weak, good = sig.assess(noise, runs=2000), sig.assess(strong, runs=2000)
    assert weak.includes_zero and weak.verdict == "not distinguishable from noise"
    assert not good.includes_zero and good.verdict == "significant" and good.t_stat > 2
    assert good.win_rate > good.breakeven_win_rate and weak.n == 200
    tiny = sig.assess([1.0, -1.0, 3.0])
    assert tiny.verdict.startswith("too few trades") and sig.assess([]).n == 0


def test_the_study_is_pre_registered():
    """The variants and settings are fixed in code, so no run can quietly drop an unflattering one."""
    assert pr.VARIANTS == ("A", "B", "C", "D") and set(pr.FILTERS) == set(pr.VARIANTS)
    assert TARGETS == (3.0, 4.0, 5.0) and PRIMARY == (4.0, None)
    assert set(PERIODS) == {"In sample 2014-2020", "Walk forward 2021-2023"}
    assert all(end.year <= 2024 for _, end in PERIODS.values()), "the holdout must stay sealed"
