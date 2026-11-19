"""The strict flag detector and the tuning that fits it to Euan's answers.

Nothing here reads a trade outcome, because phase 1 does not have any.
"""

from datetime import datetime, timedelta, timezone

import pytest

from agent_desk.flags import ticks, tune
from agent_desk.flags.candidates import BEAR, BULL
from agent_desk.flags.detector import LevelParams, Params, as_candles, detect, takes
from agent_desk.flags.tune import Item, Score

START = datetime(2016, 1, 4, tzinfo=timezone.utc)
LOOSE = Params(min_pole_atr=1.5, min_pole_efficiency=0.5, max_flag_range=0.75, max_retrace=0.70)


def rows_flat(n, price=1.0, step=0.0010):
    return [[price + (step / 2 if i % 2 else -step / 2), price + step, price - step,
             price + (step / 2 if i % 2 else -step / 2)] for i in range(n)]


def bull_window(level_bars=True):
    """Quiet bars with a small peak, then a pole through that peak, then a shallow flag."""
    rows = rows_flat(24)
    if level_bars:  # a two bar peak at 1.004, which becomes the swing high the pole breaks
        rows += [[1.0005, 1.0020, 0.9995, 1.0015], [1.0015, 1.0040, 1.0010, 1.0035],
                 [1.0035, 1.0038, 1.0005, 1.0010]]
    else:
        rows += rows_flat(3)
    rows += rows_flat(6)
    price = rows[-1][3]
    for _ in range(4):  # the pole
        o = price
        price += 0.0060
        rows.append([o, price + 0.0005, o - 0.0005, price])
    for _ in range(3):  # the flag
        o = price
        price -= 0.0012
        rows.append([o, o + 0.0004, price - 0.0004, price])
    return rows


def candles(rows):
    return as_candles(rows, START)


# ---------------------------------------------------------------- the shape


def test_a_clean_bull_flag_is_detected():
    found = detect(candles(bull_window()), len(bull_window()) - 1, BULL, LOOSE)
    assert found is not None
    assert found.direction == BULL and found.flag_bars == 3
    assert found.pole_atr >= LOOSE.min_pole_atr
    assert 0 < found.retrace <= LOOSE.max_retrace
    assert found.taken  # nothing is required of it by default


def test_the_same_window_the_other_way_up_is_a_bear_flag():
    mirrored = [[2 - r[0], 2 - r[2], 2 - r[1], 2 - r[3]] for r in bull_window()]
    found = detect(candles(mirrored), len(mirrored) - 1, BEAR, LOOSE)
    assert found is not None and found.direction == BEAR
    assert detect(candles(mirrored), len(mirrored) - 1, BULL, LOOSE) is None


def test_quiet_price_is_not_a_flag():
    rows = rows_flat(60)
    assert detect(candles(rows), len(rows) - 1, BULL, LOOSE) is None


def test_a_taller_pole_than_the_threshold_allows_is_refused():
    rows = bull_window()
    assert detect(candles(rows), len(rows) - 1, BULL, Params(min_pole_atr=50.0)) is None


def test_a_deep_flag_is_refused_when_the_retrace_limit_is_tight():
    rows = bull_window()
    assert detect(candles(rows), len(rows) - 1, BULL, LOOSE) is not None
    tight = Params(min_pole_atr=1.5, min_pole_efficiency=0.5, max_flag_range=0.75, min_retrace=0.9, max_retrace=0.95)
    assert detect(candles(rows), len(rows) - 1, BULL, tight) is None


def test_an_unknown_direction_is_refused():
    with pytest.raises(ValueError):
        detect(candles(rows_flat(40)), 39, "sideways")


# ---------------------------------------------------------------- level, retest, pin


def test_the_level_must_have_been_drawn_before_the_pole_began():
    with_level = bull_window(level_bars=True)
    without = bull_window(level_bars=False)
    assert detect(candles(with_level), len(with_level) - 1, BULL, LOOSE).broke_level
    assert not detect(candles(without), len(without) - 1, BULL, LOOSE).broke_level


def test_requiring_a_break_only_removes_detections():
    rows = bull_window(level_bars=False)
    shape_only = detect(candles(rows), len(rows) - 1, BULL, LOOSE)
    assert shape_only is not None and shape_only.taken  # it is taken on shape alone
    needs_break = Params(min_pole_atr=1.5, min_pole_efficiency=0.5, max_flag_range=0.75, max_retrace=0.70,
                         require=("break",))
    assert not takes(candles(rows), len(rows) - 1, BULL, needs_break)


def test_a_pin_at_the_end_of_the_flag_is_seen():
    rows = bull_window()
    rows[-1] = [1.0300, 1.0305, 1.0240, 1.0298]  # a long lower wick on the trigger bar
    found = detect(candles(rows), len(rows) - 1, BULL, LOOSE)
    assert found is not None and found.pin
    rows[-1] = [1.0300, 1.0305, 1.0295, 1.0298]  # no wick worth the name
    assert not detect(candles(rows), len(rows) - 1, BULL, LOOSE).pin


# ---------------------------------------------------------------- no lookahead


def test_bars_after_the_trigger_cannot_change_the_answer():
    rows = bull_window()
    trigger = len(rows) - 1
    before = detect(candles(rows), trigger, BULL, LOOSE)

    violent = rows + [[2.0 + i, 2.5 + i, 1.5 + i, 2.4 + i] for i in range(10)]
    after = detect(candles(violent)[: trigger + 1], trigger, BULL, LOOSE)
    assert after == before
    # and with the future still attached to the list the detector is handed
    assert detect(candles(violent), trigger, BULL, LOOSE) == before


def test_the_swing_levels_ignore_everything_from_the_pole_on():
    rows = bull_window()
    trigger = len(rows) - 1
    found = detect(candles(rows), trigger, BULL, LOOSE)
    assert found.level is not None
    pole_high = max(r[1] for r in rows[found.pole_start:])
    assert found.level < pole_high  # the level came from before the pole, not out of it


# ---------------------------------------------------------------- scoring and tuning


def item(direction: str, answer: str, rows, when: datetime) -> Item:
    return Item(id=f"X-{when:%Y%m%d}-{direction}", pair="EUR_USD", direction=direction, trigger_time=when,
                answer=answer, candles=tuple(as_candles(rows, when)))


def test_the_score_counts_what_it_says_it_counts():
    s = Score(tp=3, fp=1, fn=2, tn=4)
    assert s.total == 10
    assert s.agreement == pytest.approx(0.7)
    assert s.precision == pytest.approx(0.75)
    assert s.recall == pytest.approx(0.6)
    assert s.false_alarm_rate == pytest.approx(0.2)
    assert s.mcc == pytest.approx(0.4082, abs=1e-3)


def test_a_detector_that_always_rejects_has_no_correlation():
    assert Score(tp=0, fp=0, fn=30, tn=70).mcc == 0.0
    assert Score(tp=30, fp=70, fn=0, tn=0).mcc == 0.0


def test_a_perfect_and_a_perfectly_wrong_detector():
    assert Score(tp=10, fp=0, fn=0, tn=10).mcc == pytest.approx(1.0)
    assert Score(tp=0, fp=10, fn=10, tn=0).mcc == pytest.approx(-1.0)


def test_evaluating_counts_each_item_once():
    flat = rows_flat(60)
    flag = bull_window()
    items = [item(BULL, "take", flag, START), item(BULL, "reject", flag, START + timedelta(days=1)),
             item(BULL, "take", flat, START + timedelta(days=2)),
             item(BULL, "reject", flat, START + timedelta(days=3))]
    s = tune.evaluate(items, LOOSE)
    assert (s.tp, s.fp, s.fn, s.tn) == (1, 1, 1, 1)
    assert s.total == 4


def test_the_split_is_by_date_and_keeps_the_order():
    items = [item(BULL, "take", rows_flat(40), START + timedelta(days=i)) for i in range(10)]
    train, test = tune.split(items, 0.7)
    assert len(train) == 7 and len(test) == 3
    assert train[-1].trigger_time < test[0].trigger_time


def test_the_grid_is_fixed_and_small():
    grid = tune.grid()
    assert len(grid) == 405
    assert len({(p.min_pole_atr, p.min_pole_efficiency, p.max_flag_range, p.max_retrace, p.require)
                for p in grid}) == 405


def test_the_baselines_are_what_they_claim():
    items = [item(BULL, "take", rows_flat(40), START), item(BEAR, "reject", rows_flat(40), START),
             item(BEAR, "take", rows_flat(40), START)]
    assert (tune.always_reject(items).fn, tune.always_reject(items).tn) == (2, 1)
    assert (tune.always_take(items).tp, tune.always_take(items).fp) == (2, 1)
    bulls = tune.always_take_bulls(items)
    assert (bulls.tp, bulls.fp, bulls.fn, bulls.tn) == (1, 0, 1, 1)


def test_the_search_ranks_by_correlation_and_prefers_fewer_conditions():
    items = [item(BULL, "take", bull_window(), START + timedelta(days=i)) for i in range(4)]
    items += [item(BULL, "reject", rows_flat(60), START + timedelta(days=10 + i)) for i in range(4)]
    ranked = tune.search(items)
    best, score = ranked[0]
    assert score.mcc == pytest.approx(1.0)  # this toy set is perfectly separable
    assert best.require == ()  # so the simplest detector wins it
    assert all(a[1].mcc >= b[1].mcc for a, b in zip(ranked, ranked[1:]))


def test_the_disagreements_add_up_to_everything():
    items = [item(BULL, "take", bull_window(), START), item(BULL, "reject", rows_flat(60), START)]
    groups = tune.disagreements(items, LOOSE)
    assert sum(len(v) for v in groups.values()) == len(items)


# ---------------------------------------------------------------- the real answers


@pytest.mark.skipif(not tune.LABELS_FILE.exists(), reason="nothing labelled yet")
def test_the_committed_answers_load_and_split():
    items = tune.load_items()
    if not items:
        pytest.skip("no Take or Reject answers yet")
    assert all(i.answer in ("take", "reject") for i in items)  # Unsure never reaches the tuning
    assert items == sorted(items, key=lambda i: (i.trigger_time, i.id))
    train, test = tune.split(items)
    assert len(train) + len(test) == len(items)
    assert not {i.id for i in train} & {i.id for i in test}


# ---------------------------------------------------------------- fitting one cut at a time


def mixed(n_take: int, n_reject: int, direction: str = BULL) -> list[Item]:
    out = [item(direction, "take", bull_window(), START + timedelta(days=i)) for i in range(n_take)]
    out += [item(direction, "reject", rows_flat(60), START + timedelta(days=100 + i)) for i in range(n_reject)]
    return sorted(out, key=lambda i: i.trigger_time)


def test_a_cut_with_too_few_takes_is_not_fitted():
    f = tune.fit(mixed(2, 20), "thin")
    assert not f.fitted and f.params is None
    assert "too few" in f.note
    assert f.on_test.total == 0  # and nothing is reported as if it had been measured


def test_a_fit_splits_by_date_and_keeps_every_item():
    items = mixed(10, 10)
    f = tune.fit(items, "bulls")
    assert f.fitted
    assert len(f.train) + len(f.test) == len(items)
    assert f.train[-1].trigger_time <= f.test[0].trigger_time
    assert f.on_train.total == len(f.train) and f.on_test.total == len(f.test)


def test_the_reshuffle_test_leaves_the_detectors_alone():
    pytest.importorskip("numpy")
    items = mixed(10, 10)
    train, _ = tune.split(items)
    small = tune.grid()[:20]
    nulls, real = tune.null_best_mcc(train, runs=50, seed=1, params_list=small)
    assert len(nulls) == 50
    assert all(-1.0 <= n <= 1.0 for n in nulls)
    assert real == pytest.approx(max(tune.evaluate(train, p).mcc for p in small))


def test_the_reshuffle_test_is_deterministic():
    pytest.importorskip("numpy")
    train, _ = tune.split(mixed(8, 12))
    small = tune.grid()[:20]
    first = tune.null_best_mcc(train, runs=20, seed=3, params_list=small)[0]
    again = tune.null_best_mcc(train, runs=20, seed=3, params_list=small)[0]
    assert first == again


# ---------------------------------------------------------------- the tick boxes


def ticked(direction: str, answer: str, rows, when: datetime, **boxes) -> Item:
    base = item(direction, answer, rows, when)
    return Item(id=base.id, pair=base.pair, direction=base.direction, trigger_time=base.trigger_time,
                answer=base.answer, candles=base.candles, batch="candidates_bulls",
                ticks={k: boxes.get(k, False) for k in ("broke_level", "retest", "pin_at_end")})


def test_the_first_batch_is_left_out_of_the_tick_analysis():
    early = item(BULL, "take", rows_flat(40), START)  # answered before the boxes existed
    late = ticked(BULL, "take", rows_flat(40), START, broke_level=True)
    assert [i.id for i in ticks.ticked_items([early, late])] == [late.id]


def test_a_tick_that_always_goes_with_a_take_correlates_perfectly():
    items = [ticked(BULL, "take", rows_flat(40), START + timedelta(days=i), broke_level=True) for i in range(5)]
    items += [ticked(BULL, "reject", rows_flat(40), START + timedelta(days=10 + i)) for i in range(5)]
    split = ticks.split_by_tick(items, "broke_level")
    assert (split.ticked, split.ticked_takes, split.unticked, split.unticked_takes) == (5, 5, 5, 0)
    assert split.rate_ticked == 1.0 and split.rate_unticked == 0.0
    assert split.correlation == pytest.approx(1.0)


def test_a_tick_that_says_nothing_correlates_with_nothing():
    items = [ticked(BULL, "take" if i % 2 else "reject", rows_flat(40), START + timedelta(days=i),
                    broke_level=True) for i in range(8)]
    assert ticks.split_by_tick(items, "broke_level").correlation == 0.0


def test_the_interval_stays_inside_zero_and_one():
    lo, hi = ticks.wilson(10, 10)
    assert 0 < lo < 1 and hi <= 1.0
    assert ticks.wilson(0, 0) == (0.0, 0.0)
    lo, hi = ticks.wilson(1, 100)
    assert lo >= 0.0


def test_the_detector_is_compared_with_his_ticks_one_for_one():
    items = [ticked(BULL, "take", bull_window(), START, broke_level=True),
             ticked(BULL, "reject", rows_flat(60), START + timedelta(days=1))]
    seen = ticks.seen_by_detector(items, LOOSE)
    assert set(seen) == {"broke_level", "retest", "pin_at_end"}
    for agreement in seen.values():
        assert agreement.total == len(items)


def test_the_level_grid_is_fixed():
    grid = ticks.level_grid()
    assert len(grid) == 81
    assert len({(g.side_bars, g.min_prominence_atr, g.min_age_bars, g.min_touches) for g in grid}) == 81


def test_a_stricter_level_can_only_find_fewer_levels():
    rows = bull_window()
    loose = detect(candles(rows), len(rows) - 1, BULL, LOOSE)
    strict = Params(min_pole_atr=1.5, min_pole_efficiency=0.5, max_flag_range=0.75, max_retrace=0.70,
                    level=LevelParams(side_bars=4, min_prominence_atr=3.0, min_age_bars=40, min_touches=3))
    assert loose.broke_level
    assert not detect(candles(rows), len(rows) - 1, BULL, strict).broke_level
