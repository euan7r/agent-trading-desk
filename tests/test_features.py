from datetime import datetime, timedelta, timezone

import pytest

from agent_desk import features as f
from agent_desk.schemas import Candle

T0 = datetime(2026, 1, 5, tzinfo=timezone.utc)


def bars(rows, step_hours=4):
    """rows: (open, high, low, close)"""
    return [Candle(time=T0 + timedelta(hours=step_hours * i), open=o, high=h, low=l, close=c) for i, (o, h, l, c) in enumerate(rows)]


def flat(n, price=1.0, rng=0.01):
    return bars([(price, price + rng, price - rng, price)] * n)


def zigzag(points):
    """One candle per point, a tight bar around each price, so pivots are exactly the turning points."""
    return bars([(p, p + 0.0001, p - 0.0001, p) for p in points])


def test_atr_of_constant_range():
    assert f.atr(flat(30, rng=0.01), 14) == pytest.approx(0.02)


def test_atr_uses_gaps_and_wilder_smoothing():
    rows = [(1.0, 1.01, 0.99, 1.0)] * 3 + [(1.05, 1.06, 1.04, 1.05)]  # gap up: TR = 1.06 - 1.00
    c = bars(rows)
    assert f.true_ranges(c)[-1] == pytest.approx(0.06)
    # period 2: seed = mean(0.02, 0.02) = 0.02, then (0.02 * 1 + 0.06) / 2
    assert f.atr(c, 2) == pytest.approx(0.04)


def test_atr_needs_enough_candles():
    assert f.atr(flat(14), 14) is None
    with pytest.raises(ValueError):
        f.atr(flat(5), 0)


def test_ema():
    assert f.ema([1, 2, 3], 3) == pytest.approx(2.0)
    assert f.ema([1, 2, 3, 4], 3) == pytest.approx(4 * 0.5 + 2.0 * 0.5)
    assert f.ema([1, 2], 3) is None


def test_swing_points_and_uptrend_labels():
    c = zigzag([1.00, 1.01, 1.02, 1.01, 1.005, 1.015, 1.03, 1.02, 1.015, 1.025, 1.04, 1.03, 1.02])
    swings = f.label_swings(f.swing_points(c))
    assert [(s.kind, s.label) for s in swings] == [
        ("high", ""), ("low", ""), ("high", "HH"), ("low", "HL"), ("high", "HH"),
    ]
    assert f.trend_from_swings(swings) == "up"


def test_downtrend_and_range():
    down = zigzag([1.04, 1.03, 1.02, 1.03, 1.035, 1.02, 1.00, 1.01, 1.015, 1.00, 0.98, 0.99, 1.0])
    assert f.trend_from_swings(f.label_swings(f.swing_points(down))) == "down"
    # higher high but lower low: no trend
    mixed = zigzag([1.00, 1.01, 1.02, 1.01, 1.00, 1.02, 1.03, 1.01, 0.99, 1.00, 1.01])
    assert f.trend_from_swings(f.label_swings(f.swing_points(mixed))) == "range"
    assert f.trend_from_swings([]) == "range"


def test_last_bars_are_never_confirmed_pivots():
    c = zigzag([1.0, 1.0, 1.0, 1.0, 1.0, 1.01, 1.05])  # the spike is the final bar
    assert f.swing_points(c) == []


def test_key_levels():
    c = zigzag([1.00, 1.01, 1.02, 1.01, 1.005, 1.015, 1.03, 1.02, 1.015])
    lv = f.key_levels(c, f.swing_points(c), lookback=5)
    assert lv["range_high"] == pytest.approx(1.0301) and lv["range_low"] == pytest.approx(1.0049)
    assert lv["swing_highs"] == pytest.approx([1.0201, 1.0301])


def test_sessions_follow_local_clocks_and_dst():
    winter = datetime(2026, 1, 14, 13, 30, tzinfo=timezone.utc)  # 13:30 London, 08:30 New York
    assert f.active_sessions(winter) == ["london", "new_york"]
    summer = datetime(2026, 7, 15, 12, 30, tzinfo=timezone.utc)  # 13:30 London, 08:30 New York (both on DST)
    assert f.active_sessions(summer) == ["london", "new_york"]
    assert f.active_sessions(datetime(2026, 1, 14, 2, 0, tzinfo=timezone.utc)) == ["tokyo"]
    assert f.active_sessions(datetime(2026, 1, 17, 13, 30, tzinfo=timezone.utc)) == []  # Saturday
    with pytest.raises(ValueError):
        f.active_sessions(datetime(2026, 1, 14, 13, 30))


def test_build_features_shape_and_incomplete_candle_ignored():
    daily = flat(60, price=150.0, rng=0.5)
    daily.append(Candle(time=T0 + timedelta(days=99), open=150, high=190, low=150, close=189, complete=False))
    out = f.build_features("USD_JPY", daily, flat(60, price=150.0, rng=0.2), datetime(2026, 1, 14, 13, 30, tzinfo=timezone.utc))
    assert out["pip_size"] == 0.01
    assert out["D"]["last_close"] == 150.0           # the live, incomplete candle is not used
    assert out["D"]["atr_pips"] == pytest.approx(100.0)
    assert out["D"]["previous_day"] == {"high": 150.5, "low": 149.5}
    assert out["D"]["ema"]["ema200"] is None and "ema200" not in out["D"]["price_vs_ema"]
    summary = f.price_summary(out)
    assert set(summary) == {"D", "H4"} and "last_candles" not in summary["D"]


def test_too_few_candles_is_reported_not_raised():
    assert "error" in f.timeframe_features("EUR_USD", flat(3))


# ---------------------------------------------------------------- playbook v1 features


def candle(o, h, l, c, day=0):
    return Candle(time=T0 + timedelta(days=day), open=o, high=h, low=l, close=c)


def test_pin_bar_needs_a_wick_of_two_thirds_of_the_range():
    assert f.pin_bar(candle(1.008, 1.010, 1.000, 1.009)) == "bullish"   # lower wick 0.8 of the range
    assert f.pin_bar(candle(1.002, 1.010, 1.000, 1.001)) == "bearish"   # upper wick 0.8
    assert f.pin_bar(candle(1.02, 1.03, 1.00, 1.02)) == "bullish"       # exactly 2/3 counts
    assert f.pin_bar(candle(1.019, 1.03, 1.00, 1.019)) is None          # just under
    assert f.pin_bar(candle(1.001, 1.010, 1.000, 1.009)) is None        # a full bodied candle
    assert f.pin_bar(candle(1.0, 1.0, 1.0, 1.0)) is None                # no range
    assert f.pin_bar(candle(1.003, 1.010, 1.000, 1.004), min_wick_ratio=0.5) == "bearish"
    shape = f.candle_anatomy(candle(1.008, 1.010, 1.000, 1.009))
    assert shape["lower_wick"] + shape["body"] + shape["upper_wick"] == pytest.approx(1.0)


def test_ema_series_matches_ema():
    values = [1, 2, 3, 4, 5, 6]
    assert f.ema_series(values, 3)[-1] == f.ema(values, 3) and len(f.ema_series(values, 3)) == 4
    assert f.ema_series([1, 2], 3) == []


def test_ema_state_flat_and_tangled_when_price_goes_nowhere():
    state = f.ema_state([1.0] * 80, 0.02)
    assert state["ema20_flat"] and state["ema50_flat"] and state["tangled"]
    assert state["gap_atr"] == 0 and state["bars_since_cross"] is None


def test_ema_state_in_a_steady_trend():
    closes = [1.0 + 0.01 * i for i in range(120)]
    state = f.ema_state(closes, 0.02)
    # an EMA of a straight line rises with it: 5 bars x 0.01 = 2.5 ATR
    assert state["ema20_slope_atr"] == pytest.approx(2.5) and state["ema50_slope_atr"] == pytest.approx(2.5)
    assert not state["ema20_flat"] and not state["ema50_flat"] and not state["tangled"]
    assert state["gap_atr"] == pytest.approx(7.5)  # lags of 9.5 and 24.5 bars: 15 bars x 0.01 / 0.02
    assert f.ema_state([-c for c in closes], 0.02)["gap_atr"] == pytest.approx(-7.5)


def test_ema_state_tangled_after_a_recent_cross_and_none_without_history():
    closes = [1.0 - 0.001 * i for i in range(80)] + [0.92 + 0.06 * i for i in range(1, 5)]  # down, then a sharp turn
    state = f.ema_state(closes, 0.02)
    assert state["bars_since_cross"] is not None and state["bars_since_cross"] <= 5 and state["tangled"]
    assert f.ema_state([1.0] * 54, 0.02) is None      # the 50 EMA has fewer than 5 bars of history
    assert f.ema_state([1.0] * 80, None) is None      # no ATR to measure against


def test_distance_in_atr_is_signed():
    assert f.distance_in_atr(1.10, 1.08, 0.01) == pytest.approx(2.0)
    assert f.distance_in_atr(1.06, 1.08, 0.01) == pytest.approx(-2.0)
    assert f.distance_in_atr(1.06, None, 0.01) is None and f.distance_in_atr(1.06, 1.08, None) is None


def test_inside_bars_and_overlap():
    outer, inner = candle(1.00, 1.02, 0.98, 1.01), candle(1.01, 1.015, 0.99, 1.00, 1)
    assert f.is_inside_bar(inner, outer) and not f.is_inside_bar(outer, inner)
    assert f.inside_bar_run([outer, inner, candle(1.0, 1.01, 0.995, 1.0, 2)]) == 2
    assert f.inside_bar_run([inner, outer]) == 0
    assert f.overlap_ratio(flat(10), 5) == pytest.approx(1.0)                       # stacked candles: chop
    stairs = bars([(1 + 0.03 * i, 1.02 + 0.03 * i, 1 + 0.03 * i, 1.02 + 0.03 * i) for i in range(10)])
    assert f.overlap_ratio(stairs, 5) == pytest.approx(0.0)                         # each candle clears the last
    half = bars([(1.00, 1.02, 1.00, 1.02), (1.01, 1.03, 1.01, 1.03)])
    assert f.overlap_ratio(half, 1) == pytest.approx(0.5)
    assert f.overlap_ratio(flat(5), 5) is None


def test_build_features_carries_everything_the_playbook_references():
    daily = flat(60, price=150.0, rng=0.5)
    daily.append(Candle(time=T0 + timedelta(days=30), open=150.4, high=150.5, low=148.5, close=150.45))  # bullish pin
    friday_evening = datetime(2026, 1, 16, 16, 30, tzinfo=timezone.utc)
    out = f.build_features("USD_JPY", daily, flat(60, price=150.0, rng=0.2), friday_evening, price=150.0)
    d = out["D"]
    assert out["clock_uk"] == {"day": "Friday", "time": "16:30"}
    assert d["recent_pin_bars"] == [
        {"t": "2026-02-04 00:00", "direction": "bullish", "wick_ratio": 0.95, "wick_extreme": 148.5, "close": 150.45}
    ]
    assert d["last_candle_shape"]["lower_wick"] == 0.95
    assert d["previous_day"] == {"high": 150.5, "low": 148.5}
    assert d["range_state"]["price_inside_previous_day"] is True
    assert d["range_state"]["inside_bar"] is False and d["range_state"]["overlap_ratio"] is not None
    assert d["ema_state"]["ema20_flat"] and d["ema_state"]["tangled"]
    assert 0.3 < d["dist_from_ema20_atr"] < 0.5   # closed 0.45 above a flat EMA, ATR about 1
    assert d["trend"] in {"up", "down", "range"} and d["atr"] and d["ema"]["ema50"]
    h4 = out["H4"]
    assert h4["recent_pin_bars"] == [] and h4["range_state"]["inside_bars_in_a_row"] == 59
    assert "price_inside_previous_day" not in h4["range_state"]
    outside = f.build_features("USD_JPY", daily, flat(60, price=150.0, rng=0.2), friday_evening, price=151.0)
    assert outside["D"]["range_state"]["price_inside_previous_day"] is False
