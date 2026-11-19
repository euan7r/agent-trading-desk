"""Phase 1 of the flag study: the loose finder, the sample, the answers file and the labelling page.

Nothing here reads a trade outcome, because phase 1 does not have any.
"""

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from agent_desk.backtest.data import Bar
from agent_desk.flags import candidates as cand
from agent_desk.flags import labels as lbl
from agent_desk.flags import levels as lvl
from agent_desk.flags.labels import Label, LabelStore, parse_uk_time

START = datetime(2016, 1, 4, tzinfo=timezone.utc)


def bar(i: int, o: float, h: float, l: float, c: float) -> Bar:
    """One 4H bar with no spread, so the mid is exactly what the test wrote."""
    return Bar(START + timedelta(hours=4 * i), (o, h, l, c), (o, h, l, c))


def flat(n: int, price: float = 1.0, start: int = 0) -> list[Bar]:
    """Quiet bars that drift nowhere, to give the ATR something to chew on."""
    out = []
    for i in range(n):
        base = price + (0.0005 if i % 2 else -0.0005)
        out.append(bar(start + i, base, base + 0.0010, base - 0.0010, base))
    return out


def bull_flag() -> list[Bar]:
    """Quiet, then a four bar pole, then a shallow three bar drift back: a textbook bull flag."""
    bars = flat(30)
    price = 1.0
    for i in range(4):  # the pole: four strong up bars
        o = price
        price += 0.0060
        bars.append(bar(30 + i, o, price + 0.0005, o - 0.0005, price))
    top = price
    for i in range(3):  # the flag: a shallow drift back on small bars
        o = price
        price -= 0.0012
        bars.append(bar(34 + i, o, o + 0.0004, price - 0.0004, price))
    assert top - price < 0.0240  # it gives back well under the pole
    return bars


# ---------------------------------------------------------------- the loose pattern


def test_a_textbook_bull_flag_is_found():
    found = cand.find_candidates(bull_flag(), "EUR_USD", cand.START, cand.END)
    assert [c.direction for c in found] == [cand.BULL]
    c = found[0]
    assert c.pole_bars == 3 and c.flag_bars == 3  # the smallest version of the shape that qualifies
    assert c.pole_atr > cand.MIN_POLE_ATR
    assert 0 < c.retrace < cand.MAX_RETRACE
    assert c.trigger_time == START + timedelta(hours=4 * 36)
    assert c.id == f"EUR_USD-{c.trigger_time:%Y%m%dT%H%M}Z-bull" and c.year == 2016


def test_a_mirror_image_is_found_as_a_bear_flag():
    mirrored = [Bar(b.time, tuple(2 - x for x in (b.bid[0], b.bid[2], b.bid[1], b.bid[3])),
                    tuple(2 - x for x in (b.ask[0], b.ask[2], b.ask[1], b.ask[3])))
                for b in bull_flag()]
    found = cand.find_candidates(mirrored, "EUR_USD", cand.START, cand.END)
    assert [c.direction for c in found] == [cand.BEAR]


def test_quiet_price_produces_nothing():
    assert cand.find_candidates(flat(120), "EUR_USD", cand.START, cand.END) == []


def test_a_flag_that_gives_the_whole_pole_back_is_not_a_flag():
    bars = flat(30)
    price = 1.0
    for i in range(4):
        o = price
        price += 0.0060
        bars.append(bar(30 + i, o, price + 0.0005, o - 0.0005, price))
    for i in range(3):  # straight back down through the start of the pole
        o = price
        price -= 0.0090
        bars.append(bar(34 + i, o, o + 0.0004, price - 0.0004, price))
    assert cand.find_candidates(bars, "EUR_USD", cand.START, cand.END) == []


def test_candidates_are_not_stacked_on_top_of_each_other():
    bars = bull_flag()
    found = cand.find_candidates(bars, "EUR_USD", cand.START, cand.END)
    triggers = [c.trigger_time for c in found if c.direction == cand.BULL]
    gaps = [(b - a).total_seconds() / (4 * 3600) for a, b in zip(triggers, triggers[1:])]
    assert all(g >= cand.MIN_GAP_BARS for g in gaps)


# ---------------------------------------------------------------- nothing after the trigger


def test_bars_after_the_trigger_cannot_change_a_candidate():
    bars = bull_flag()
    before = cand.find_candidates(bars, "EUR_USD", cand.START, cand.END)
    trigger = before[0].trigger_time

    twisted = list(bars)
    for i in range(12):  # a violent future that the finder must never see
        p = 1.5 + i
        twisted.append(bar(len(bars) + i, p, p + 0.5, p - 0.5, p + 0.4))
    after = [c for c in cand.find_candidates(twisted, "EUR_USD", cand.START, cand.END) if c.trigger_time <= trigger]
    assert after == before

    cut = [b for b in bars if b.time <= trigger]
    assert cand.find_candidates(cut, "EUR_USD", cand.START, cand.END) == before


def test_the_window_ends_at_the_trigger_bar():
    bars = flat(200)
    trigger = bars[120].time
    win = cand.window(bars, trigger, count=80)
    assert len(win) == 80
    assert win[-1].time == trigger
    assert all(b.time <= trigger for b in win)

    short = cand.window(bars, bars[5].time, count=80)  # not enough history yet: what there is, no more
    assert len(short) == 6 and short[-1].time == bars[5].time

    with pytest.raises(KeyError):
        cand.window(bars, trigger + timedelta(minutes=7))


# ---------------------------------------------------------------- sampling


def made(pair: str, year: int, direction: str, n: int) -> list[cand.Candidate]:
    out = []
    for i in range(n):
        t = datetime(year, 1, 1, tzinfo=timezone.utc) + timedelta(hours=4 * i)
        out.append(cand.Candidate(id=f"{pair}-{t:%Y%m%dT%H%M}Z-{direction}", pair=pair, direction=direction,
                                  trigger_time=t, year=year, pole_bars=4, flag_bars=3, pole_atr=2.0, retrace=0.3))
    return out


def population() -> list[cand.Candidate]:
    out = []
    for pair, n in (("EUR_USD", 40), ("GBP_USD", 25), ("USD_JPY", 3)):  # one deliberately thin pair
        for year in (2014, 2015):
            for direction in (cand.BULL, cand.BEAR):
                out += made(pair, year, direction, n)
    return out


def test_the_sample_is_spread_over_pair_year_and_direction():
    picked = cand.stratified_sample(population(), size=120, seed=cand.SEED)
    assert len(picked) == 120
    assert len({c.id for c in picked}) == 120
    cells = {}
    for c in picked:
        cells[c.key()] = cells.get(c.key(), 0) + 1
    assert set(cells) == {(p, y, d) for p in ("EUR_USD", "GBP_USD", "USD_JPY")
                          for y in (2014, 2015) for d in (cand.BULL, cand.BEAR)}
    assert cells[("USD_JPY", 2014, cand.BULL)] == 3  # a thin cell gives everything it has, no more
    fat = [n for k, n in cells.items() if k[0] != "USD_JPY"]
    assert max(fat) - min(fat) <= 1  # what the thin cells cannot supply is shared evenly by the rest


def test_the_sample_is_the_same_every_time_and_not_in_pair_order():
    first = cand.stratified_sample(population(), size=60, seed=cand.SEED)
    again = cand.stratified_sample(list(reversed(population())), size=60, seed=cand.SEED)
    assert [c.id for c in first] == [c.id for c in again]
    assert len({c.pair for c in first[:6]}) > 1  # not all of one pair up front


def test_asking_for_more_than_exists_returns_everything():
    picked = cand.stratified_sample(made("EUR_USD", 2014, cand.BULL, 5), size=200, seed=1)
    assert len(picked) == 5


# ---------------------------------------------------------------- the blind chart


def test_rescaling_keeps_the_shape_and_loses_the_price_level():
    window = [[1.1000, 1.1100, 1.0950, 1.1050], [1.1050, 1.1200, 1.1000, 1.1150]]
    out = cand.rescale(window)
    assert out[0][3] == 100.0
    ratio = out[1][1] / out[0][1]
    assert ratio == pytest.approx(window[1][1] / window[0][1], rel=1e-6)  # the window is rounded for the axis
    assert cand.rescale([]) == []


# ---------------------------------------------------------------- the answers file


def store(tmp_path: Path) -> LabelStore:
    return LabelStore(tmp_path / "flag_labels.csv", tmp_path / "added_flags.csv")


def label(cid: str, answer: str, **kw) -> Label:
    return Label(candidate_id=cid, pair="EUR_USD", direction="bull",
                 trigger_time="2016-03-08T06:00:00+00:00", answer=answer, **kw)


def test_an_answer_is_on_disk_at_once_and_can_be_changed(tmp_path):
    s = store(tmp_path)
    s.save(label("a", "take", broke_level=True, note="clean pole"))
    assert s.path.exists()
    row = s.read()["a"]
    assert row["answer"] == "take" and row["broke_level"] == "true" and row["retest"] == "false"
    assert row["note"] == "clean pole" and row["labelled_at"]

    s.save(label("b", "reject"))
    s.save(label("a", "unsure"))  # second thoughts replace the row, they do not add one
    assert len(s.read()) == 2 and s.read()["a"]["answer"] == "unsure"
    assert s.counts() == {"take": 0, "reject": 1, "unsure": 1}


def test_labelling_resumes_where_it_stopped(tmp_path):
    s = store(tmp_path)
    order = ["a", "b", "c"]
    assert s.resume_at(order) == 0
    s.save(label("a", "take"))
    assert s.resume_at(order) == 1
    s.save(label("b", "reject"))
    s.save(label("c", "take"))
    assert s.resume_at(order) == 3  # everything answered: past the end


def test_a_gap_in_the_middle_is_where_it_picks_up(tmp_path):
    s = store(tmp_path)
    s.save(label("a", "take"))
    s.save(label("c", "take"))
    assert s.resume_at(["a", "b", "c"]) == 1


def test_a_flag_the_finder_missed_is_recorded_in_uk_time(tmp_path):
    s = store(tmp_path)
    summer = s.add_missed("GBP_USD", "bear", "2017-06-14 13:00", "obvious one")
    winter = s.add_missed("USD_JPY", "bull", "2017-12-14 13:00")
    assert summer["trigger_utc"] == "2017-06-14T12:00:00+00:00"  # BST is an hour ahead
    assert winter["trigger_utc"] == "2017-12-14T13:00:00+00:00"  # GMT is not
    assert [r["pair"] for r in s.added()] == ["GBP_USD", "USD_JPY"]
    assert s.added()[0]["note"] == "obvious one"


def test_an_unreadable_time_is_refused(tmp_path):
    with pytest.raises(ValueError):
        parse_uk_time("last tuesday")


# ---------------------------------------------------------------- the committed candidate file


@pytest.mark.skipif(not cand.CANDIDATES_FILE.exists(), reason="run scripts/find_flag_candidates.py first")
def test_the_committed_candidates_are_sane():
    payload = cand.read()
    rows = payload["candidates"]
    assert payload["granularity"] == "H4" and payload["period"] == ["2014-01-01", "2021-01-01"]
    assert 150 <= len(rows) <= cand.SAMPLE_SIZE
    assert len({r["id"] for r in rows}) == len(rows)
    for r in rows:
        assert r["direction"] in (cand.BULL, cand.BEAR)
        assert 2014 <= r["year"] <= 2020
        assert datetime(2014, 1, 1, tzinfo=timezone.utc) <= datetime.fromisoformat(r["trigger_time"])
        assert datetime.fromisoformat(r["trigger_time"]) < datetime(2021, 1, 1, tzinfo=timezone.utc)
        assert 1 < len(r["candles"]) <= cand.WINDOW_BARS
        assert all(len(c) == 4 and c[1] >= max(c[0], c[3]) >= min(c[0], c[3]) >= c[2] for c in r["candles"])
    years = {r["year"] for r in rows}
    assert years == set(range(2014, 2021))
    assert {r["pair"] for r in rows} == {"EUR_USD", "GBP_USD", "USD_JPY"}


# ---------------------------------------------------------------- the page


st_mod = pytest.importorskip("streamlit")
from streamlit.testing.v1 import AppTest  # noqa: E402

APP = str(Path(__file__).resolve().parent.parent / "dashboard" / "label_flags.py")


@pytest.fixture
def page(tmp_path, monkeypatch):
    """The labelling page pointed at a small candidate file and an empty answers file."""
    payload = {
        "generated": "2026-01-01T00:00:00+00:00", "window_bars": 80, "granularity": "H4",
        "period": ["2014-01-01", "2021-01-01"], "seed": 7, "found": 3, "sampled": 3,
        "thresholds": {}, "found_by_cell": {},
        "candidates": [
            {"id": f"EUR_USD-2016030{i}T0600Z-bull", "pair": "EUR_USD", "direction": "bull",
             "trigger_time": f"2016-03-0{i}T06:00:00+00:00", "year": 2016, "pole_bars": 4, "flag_bars": 3,
             "pole_atr": 2.0, "retrace": 0.3, "digits": 5,
             "candles": [[1.0 + j / 1000, 1.001 + j / 1000, 0.999 + j / 1000, 1.0005 + j / 1000] for j in range(40)]}
            for i in (1, 2, 3)
        ],
    }
    path = tmp_path / "candidates.json"
    cand.write(payload, path)
    monkeypatch.setenv("DESK_FLAG_CANDIDATES", str(tmp_path))  # the whole folder: every batch in it
    monkeypatch.setenv("DESK_FLAG_LABELS", str(tmp_path / "flag_labels.csv"))
    monkeypatch.setenv("DESK_FLAG_ADDED", str(tmp_path / "added_flags.csv"))
    st_mod.cache_data.clear()
    yield tmp_path
    st_mod.cache_data.clear()


def run(page_dir: Path) -> AppTest:
    at = AppTest.from_file(APP, default_timeout=30).run()
    assert not at.exception
    return at


def test_the_page_shows_a_candidate_and_no_identifying_detail(page):
    at = run(page)
    words = " ".join(str(getattr(el, "value", "")) + " " + str(getattr(el, "label", ""))
                     for kind in ("title", "caption", "subheader", "markdown", "text")
                     for el in getattr(at, kind))
    assert "EUR_USD" not in words and "2016" not in words
    assert [b.label for b in at.button] == ["Take (T)", "Reject (R)", "Unsure (U)", "Back (B)", "Add"]
    assert len(at.radio) == 1 and at.radio[0].value == "Label new ones"  # the new pass, bulls only
    assert sorted(c.label for c in at.checkbox) == sorted(
        ["Pole broke a level", "Retest of the level", "Pin at the end of the flag", "Include bear setups"])
    bears = next(c for c in at.checkbox if c.label == "Include bear setups")
    assert bears.value is False  # bulls only unless asked otherwise


def test_an_answer_is_saved_and_the_page_moves_on(page):
    at = run(page)
    at.checkbox[0].check().run()
    at.button[0].click().run()  # Take
    rows = LabelStore(page / "flag_labels.csv", page / "added_flags.csv").read()
    assert len(rows) == 1
    row = next(iter(rows.values()))
    assert row["answer"] == "take" and row["broke_level"] == "true" and row["pair"] == "EUR_USD"
    assert at.session_state["index"] == 1
    assert "1 of 3 answered" in at.progress[0].text


def test_back_returns_to_the_previous_candidate_with_its_answer(page):
    at = run(page)
    at.button[1].click().run()  # Reject the first
    assert at.session_state["index"] == 1
    at.button[3].click().run()  # Back
    assert at.session_state["index"] == 0
    assert "already answered: reject" in " ".join(str(c.value) for c in at.caption)


def test_a_finished_run_resumes_at_the_end(page):
    store = LabelStore(page / "flag_labels.csv", page / "added_flags.csv")
    for i in (1, 2, 3):
        store.save(label(f"EUR_USD-2016030{i}T0600Z-bull", "take"))
    at = run(page)
    assert at.session_state["index"] == 3
    assert any("Nothing left in this pass" in str(el.value) for el in at.success)


# ---------------------------------------------------------------- a second batch


def payload_of(ids, direction=cand.BULL):
    return {"generated": "2026-01-01T00:00:00+00:00", "window_bars": 80, "granularity": "H4",
            "period": ["2014-01-01", "2021-01-01"], "seed": 7, "found": len(ids), "sampled": len(ids),
            "thresholds": {}, "found_by_cell": {},
            "candidates": [{"id": i, "pair": "EUR_USD", "direction": direction,
                            "trigger_time": "2016-03-01T06:00:00+00:00", "year": 2016, "pole_bars": 4,
                            "flag_bars": 3, "pole_atr": 2.0, "retrace": 0.3, "digits": 5,
                            "candles": [[1.0, 1.001, 0.999, 1.0]] * 40} for i in ids]}


def test_batches_are_read_in_order_and_never_twice(tmp_path):
    cand.write(payload_of(["a", "b"]), tmp_path / "candidates.json")
    cand.write(payload_of(["b", "c"]), tmp_path / "candidates_bulls.json")  # b overlaps on purpose
    merged = cand.read_all(tmp_path)
    assert [c["id"] for c in merged["candidates"]] == ["a", "b", "c"]
    assert [c["batch"] for c in merged["candidates"]] == ["candidates", "candidates", "candidates_bulls"]
    assert merged["batches"] == ["candidates.json", "candidates_bulls.json"]
    assert merged["sampled"] == 3


def test_reading_a_folder_with_no_batches_says_so(tmp_path):
    with pytest.raises(FileNotFoundError):
        cand.read_all(tmp_path)


def test_a_second_batch_can_ask_for_one_direction_and_skip_what_is_done():
    pool = (made("EUR_USD", 2014, cand.BULL, 6) + made("EUR_USD", 2014, cand.BEAR, 6)
            + made("GBP_USD", 2014, cand.BULL, 6))
    done = {pool[0].id, pool[1].id}
    kept = [c for c in pool if c.direction == cand.BULL and c.id not in done]
    picked = cand.stratified_sample(kept, len(kept), cand.SEED, shuffle=False)
    assert len(picked) == 10
    assert all(c.direction == cand.BULL for c in picked)
    assert not {c.id for c in picked} & done


def test_an_unshuffled_batch_stays_even_if_labelling_stops_early():
    pool = made("EUR_USD", 2014, cand.BULL, 20) + made("GBP_USD", 2014, cand.BULL, 20)
    picked = cand.stratified_sample(pool, len(pool), cand.SEED, shuffle=False)
    for stop in (4, 10, 30):
        pairs = {}
        for c in picked[:stop]:
            pairs[c.pair] = pairs.get(c.pair, 0) + 1
        assert max(pairs.values()) - min(pairs.values()) <= 1


@pytest.mark.skipif(not (cand.LABELS_DIR / "candidates_bulls.json").exists(), reason="no second batch yet")
def test_the_committed_second_batch_is_bulls_the_first_one_missed():
    first = {c["id"] for c in cand.read()["candidates"]}
    second = cand.read(cand.LABELS_DIR / "candidates_bulls.json")
    assert second["directions"] == [cand.BULL]
    assert second["ordered"] == "round robin over the cells"
    rows = second["candidates"]
    assert rows and all(r["direction"] == cand.BULL for r in rows)
    assert not {r["id"] for r in rows} & first
    assert len({r["id"] for r in rows}) == len(rows)


def test_the_page_walks_on_into_a_second_batch(page):
    cand.write(payload_of(["later-1", "later-2"]), page / "candidates_bulls.json")
    store = LabelStore(page / "flag_labels.csv", page / "added_flags.csv")
    for i in (1, 2, 3):
        store.save(label(f"EUR_USD-2016030{i}T0600Z-bull", "take"))
    st_mod.cache_data.clear()
    at = run(page)
    assert at.session_state["index"] == 3  # the first batch is done, so it carries on into the second
    assert "3 of 5 answered" in at.progress[0].text
    assert not at.success  # not finished: there are two more to do


# ---------------------------------------------------------------- the two passes


def test_the_queue_picks_the_pass_and_the_side():
    rows = [{"id": "a", "direction": cand.BULL}, {"id": "b", "direction": cand.BEAR},
            {"id": "c", "direction": cand.BULL}]
    assert [c["id"] for c in lbl.queue(rows, {"a"}, lbl.NEW)] == ["a", "c"]  # bulls, answered ones kept
    assert [c["id"] for c in lbl.queue(rows, {"a"}, lbl.REVIEW)] == ["a"]
    assert [c["id"] for c in lbl.queue(rows, set(), lbl.REVIEW)] == []
    assert [c["id"] for c in lbl.queue(rows, {"a"}, lbl.NEW, (cand.BULL, cand.BEAR))] == ["a", "b", "c"]
    with pytest.raises(ValueError):
        lbl.queue(rows, set(), "sideways")


def test_the_review_pass_walks_the_answered_ones_and_keeps_their_answers(page):
    store = LabelStore(page / "flag_labels.csv", page / "added_flags.csv")
    store.save(label("EUR_USD-20160301T0600Z-bull", "reject"))
    store.save(label("EUR_USD-20160303T0600Z-bull", "take"))
    at = run(page)
    at.radio[0].set_value("Review answered").run()

    assert at.session_state["index"] == 0  # a new pass starts at its own beginning
    assert "2 candidates in this pass" in " ".join(str(c.value) for c in at.caption)
    assert "Keep reject (K)" in [b.label for b in at.button]

    at.checkbox(key="retest::EUR_USD-20160301T0600Z-bull").check().run()
    next(b for b in at.button if b.label == "Keep reject (K)").click().run()

    row = store.read()["EUR_USD-20160301T0600Z-bull"]
    assert row["answer"] == "reject" and row["retest"] == "true"  # the answer survived, the tick landed
    assert at.session_state["index"] == 1


def test_an_empty_review_pass_says_so(page):
    at = run(page)
    at.radio[0].set_value("Review answered").run()
    assert any("Nothing in this pass yet" in str(el.value) for el in at.info)


def test_bear_setups_only_appear_when_asked(page):
    extra = payload_of(["a-bear"], direction=cand.BEAR)
    cand.write(extra, page / "candidates_bears.json")
    st_mod.cache_data.clear()
    at = run(page)
    assert "3 candidates in this pass" in " ".join(str(c.value) for c in at.caption)
    next(c for c in at.checkbox if c.label == "Include bear setups").check().run()
    assert "4 candidates in this pass" in " ".join(str(c.value) for c in at.caption)


# ---------------------------------------------------------------- pointing at the level


def pick(cid="a", no=1, bar=10, anchor="high", price=1.2345, reactions=()):
    return lvl.Pick(candidate_id=cid, pair="EUR_USD", direction="bull",
                    trigger_time="2016-03-01T06:00:00+00:00", level_no=no, bar_index=bar,
                    anchor=anchor, price=price, reactions=reactions)


def test_the_level_price_comes_from_the_candle_it_was_anchored_to():
    window = [[1.0, 1.5, 0.5, 1.2], [1.2, 1.6, 1.1, 1.3]]
    assert lvl.price_at(window, 0, "high") == 1.5
    assert lvl.price_at(window, 0, "low") == 0.5
    assert lvl.price_at(window, 1, "close") == 1.3
    with pytest.raises(ValueError):
        lvl.price_at(window, 0, "middle")
    with pytest.raises(IndexError):
        lvl.price_at(window, 5, "high")


def test_a_long_points_at_a_high_and_a_short_at_a_low():
    assert lvl.default_anchor("bull") == "high"
    assert lvl.default_anchor("bear") == "low"


def test_a_pick_is_saved_and_a_correction_replaces_it(tmp_path):
    s = lvl.PickStore(tmp_path / "level_picks.csv")
    s.save([pick(bar=10, reactions=(3, 7))], "a")
    rows = s.read()
    assert len(rows) == 1 and rows[0]["bar_index"] == "10" and rows[0]["reactions"] == "3 7"

    s.save([pick(bar=22)], "a")  # second thoughts about the same chart
    assert [r["bar_index"] for r in s.read()] == ["22"]

    s.save([pick(bar=22), pick(no=2, bar=40)], "a")  # two levels on one chart
    assert sorted(r["level_no"] for r in s.read()) == ["1", "2"]
    assert len(s.by_candidate()["a"]) == 2


def test_a_chart_with_no_level_to_point_at_is_remembered_as_looked_at(tmp_path):
    s = lvl.PickStore(tmp_path / "level_picks.csv")
    s.skip("a")
    assert s.done() == {"a"}
    assert s.read()[0]["bar_index"] == "-1"  # looked at, nothing pointed at
    assert s.resume_at(["a", "b"]) == 1


def test_pointing_resumes_where_it_stopped(tmp_path):
    s = lvl.PickStore(tmp_path / "level_picks.csv")
    assert s.resume_at(["a", "b", "c"]) == 0
    s.save([pick(cid="a")], "a")
    s.save([pick(cid="c")], "c")
    assert s.resume_at(["a", "b", "c"]) == 1  # the gap, not the end


def test_only_the_charts_he_ticked_a_level_on_are_queued():
    rows = [{"id": "a", "direction": cand.BULL}, {"id": "b", "direction": cand.BULL},
            {"id": "c", "direction": cand.BEAR}]
    answers = {"a": {"broke_level": "true"}, "b": {"broke_level": "false"},
               "c": {"broke_level": "true"}}
    assert [c["id"] for c in lvl.queue(rows, answers)] == ["a"]  # b has no level, c is a short
    assert [c["id"] for c in lvl.queue(rows, answers, directions=(cand.BULL, cand.BEAR))] == ["a", "c"]


LEVELS_APP = str(Path(__file__).resolve().parent.parent / "dashboard" / "label_levels.py")


@pytest.fixture
def levels_page(page, monkeypatch):
    """The pointing page over two charts whose level box was ticked."""
    store = LabelStore(page / "flag_labels.csv", page / "added_flags.csv")
    for i in (1, 2, 3):
        store.save(Label(candidate_id=f"EUR_USD-2016030{i}T0600Z-bull", pair="EUR_USD", direction="bull",
                         trigger_time=f"2016-03-0{i}T06:00:00+00:00", answer="take",
                         broke_level=i < 3))  # the third one had no level
    monkeypatch.setenv("DESK_FLAG_PICKS", str(page / "level_picks.csv"))
    st_mod.cache_data.clear()
    yield page
    st_mod.cache_data.clear()


def test_the_pointing_page_queues_only_the_ticked_charts(levels_page):
    at = AppTest.from_file(LEVELS_APP, default_timeout=30).run()
    assert not at.exception
    assert "0 of 2 pointed at" in at.progress[0].text  # the third is not in the queue
    assert any("1 of 2" in str(el.value) for el in at.subheader)
    save = next(b for b in at.button if b.label == "Save and next")
    assert save.disabled  # nothing has been pointed at yet
    words = " ".join(str(getattr(el, "value", "")) for el in at.caption)
    assert "EUR_USD" not in words and "2016" not in words  # still blind


def test_a_chart_with_nothing_to_point_at_moves_on(levels_page):
    at = AppTest.from_file(LEVELS_APP, default_timeout=30).run()
    next(b for b in at.button if b.label == "No level to point at").click().run()
    store = lvl.PickStore(levels_page / "level_picks.csv")
    assert store.done() == {"EUR_USD-20160301T0600Z-bull"}
    assert at.session_state["index"] == 1
    assert "1 of 2 pointed at" in at.progress[0].text
