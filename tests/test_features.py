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
