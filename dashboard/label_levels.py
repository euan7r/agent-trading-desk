"""Point at the level: click the candle that makes it, on every chart where you ticked the box.

    streamlit run dashboard/label_levels.py

Same blind charts as the labelling page — no pair, no dates, prices rescaled so the window opens
at 100 — because the point is to read them the way they were read the first time. Clicking a
candle draws the level across the chart at that candle's high (its low, for a short), which
anchors the level to a bar and not just a price. Optionally, switch to Reactions and click the
earlier bars where price reacted to that level: that is "it died there twice" in clicks.

Read only, like the rest of `dashboard/`. Picks go to `data/labels/level_picks.csv` as they are
made. Layout only: the queue, the prices and the file live in `agent_desk/flags/`.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from agent_desk.flags import candidates as cand  # noqa: E402
from agent_desk.flags import labels as lbl  # noqa: E402
from agent_desk.flags import levels as lvl  # noqa: E402

CANDIDATES = Path(os.environ["DESK_FLAG_CANDIDATES"]) if os.environ.get("DESK_FLAG_CANDIDATES") else None
LABELS = Path(os.environ.get("DESK_FLAG_LABELS") or lbl.LABELS_FILE)
PICKS = Path(os.environ.get("DESK_FLAG_PICKS") or lvl.PICKS_FILE)
HEIGHT = 520

st.set_page_config(page_title="Where is the level?", page_icon="📏", layout="wide")


def batch_files() -> list[Path]:
    if CANDIDATES is None:
        return cand.batches()
    return cand.batches(CANDIDATES) if CANDIDATES.is_dir() else [CANDIDATES]


@st.cache_data(show_spinner=False)
def load(stamps: tuple[tuple[str, float], ...]) -> dict:
    return cand.read_all(files=[Path(name) for name, _ in stamps])


def store() -> lvl.PickStore:
    return lvl.PickStore(PICKS)


def chart(window: list[list[float]], level: float | None, reactions: list[int], key: str):
    """The blind candles, plus the level line and any reaction marks. A click selects a bar."""
    shown = cand.rescale(window)
    frame = pd.DataFrame(
        [{"i": i, "open": o, "high": h, "low": lo, "close": c, "up": "up" if c >= o else "down"}
         for i, (o, h, lo, c) in enumerate(shown)])
    pick = alt.selection_point(name="pick", fields=["i"], on="click", clear=False)
    axis = alt.Axis(title=None, labels=False, ticks=False, domain=False)
    base = alt.Chart(frame).encode(x=alt.X("i:O", axis=axis))
    colour = alt.Color("up:N", scale=alt.Scale(domain=["up", "down"], range=["#16a34a", "#dc2626"]),
                       legend=None)
    wick = base.mark_rule().encode(y=alt.Y("low:Q", scale=alt.Scale(zero=False), title=None), y2="high:Q",
                                   color=colour)
    body = base.mark_bar(size=6).encode(y="open:Q", y2="close:Q", color=colour)
    # A full height, invisible column per bar, so a click anywhere above or below the candle still
    # picks it. Clicking a six pixel wick is not a thing to ask of anyone.
    hit = base.mark_rule(size=11, opacity=0).add_params(pick)
    layers = [wick, body, hit]
    if level is not None:
        at = cand.rescale(window)[0][3] * level / window[0][3]  # the same rescaling, applied to one price
        layers.append(alt.Chart(pd.DataFrame({"y": [at]})).mark_rule(color="#2563eb", strokeDash=[6, 4],
                                                                     size=2).encode(y="y:Q"))
    if reactions:
        marks = frame[frame["i"].isin(reactions)]
        layers.append(alt.Chart(marks).mark_point(shape="triangle-up", size=90, color="#2563eb",
                                                  filled=True).encode(x=alt.X("i:O", axis=axis), y="low:Q"))
    return st.altair_chart(alt.layer(*layers).properties(height=HEIGHT), key=key, on_select="rerun")


def clicked_bar(key: str) -> int | None:
    """Which candle was clicked on this rerun, if any."""
    state = st.session_state.get(key)
    rows = ((state or {}).get("selection") or {}).get("pick") or []
    return int(rows[-1]["i"]) if rows else None


def reset(candidate_id: str) -> None:
    for slot in ("level", "second", "reactions", "anchor", "note", "last"):
        st.session_state.pop(f"{slot}::{candidate_id}", None)


def advance(step: int, total: int) -> None:
    st.session_state.index = min(max(st.session_state.index + step, 0), total)


def save(candidate: dict, total: int) -> None:
    cid = candidate["id"]
    anchor = st.session_state.get(f"anchor::{cid}", lvl.default_anchor(candidate["direction"]))
    reactions = tuple(sorted(st.session_state.get(f"reactions::{cid}", [])))
    note = st.session_state.get(f"note::{cid}", "").strip()
    picks = []
    for n, slot in enumerate(("level", "second"), start=1):
        bar = st.session_state.get(f"{slot}::{cid}")
        if bar is None:
            continue
        picks.append(lvl.Pick(candidate_id=cid, pair=candidate["pair"], direction=candidate["direction"],
                              trigger_time=candidate["trigger_time"], level_no=n, bar_index=bar,
                              anchor=anchor, price=lvl.price_at(candidate["candles"], bar, anchor),
                              reactions=reactions if n == 1 else (), note=note))
    if picks:
        store().save(picks, cid)
        advance(1, total)


def skip(candidate: dict, total: int) -> None:
    store().skip(candidate["id"])
    advance(1, total)


# ---------------------------------------------------------------- the page

files = [p for p in batch_files() if p.exists()]
if not files:
    st.error("No candidates in data/labels. Run: python scripts/find_flag_candidates.py")
    st.stop()

payload = load(tuple((str(p), p.stat().st_mtime) for p in files))
answers = lbl.LabelStore(LABELS).read()
queue = lvl.queue(payload["candidates"], answers)
order = [c["id"] for c in queue]
picks = store().by_candidate()

st.title("Where is the level?")
st.caption("Every chart where you ticked *pole broke a level*. Click the candle that makes the level; "
           "the line draws itself at that candle's high. Saved to data/labels/level_picks.csv.")

if not order:
    st.info("Nothing to point at yet: no answer in data/labels/flag_labels.csv has the level box ticked.")
    st.stop()

if "index" not in st.session_state:
    st.session_state.index = store().resume_at(order)
index = st.session_state.index
done = len(store().done() & set(order))
st.progress(done / len(order), text=f"{done} of {len(order)} pointed at")

if index >= len(order):
    st.success("Every chart has a level on it. Tell Claude the levels are done.")
    st.button("Back", on_click=advance, args=(-1, len(order)))
    st.stop()

candidate = queue[index]
cid = candidate["id"]
key = f"chart::{cid}"
anchor_key, note_key = f"anchor::{cid}", f"note::{cid}"
st.session_state.setdefault(anchor_key, lvl.default_anchor(candidate["direction"]))
st.session_state.setdefault(f"reactions::{cid}", [])
if prior := picks.get(cid):
    st.session_state.setdefault(f"level::{cid}", int(prior[0]["bar_index"]))

left, right = st.columns([3, 1])
with right:
    st.subheader(f"{index + 1} of {len(order)}")
    mode = st.radio("Clicks set", ["The level", "A second level", "Reactions to it"],
                    help="Switch before clicking: the first two place a line, the third marks bars where "
                         "price reacted to the level you placed.")
    st.radio("Anchor the line to the candle's", lvl.ANCHORS, key=anchor_key, horizontal=True)
    bar = st.session_state.get(f"level::{cid}")
    second = st.session_state.get(f"second::{cid}")
    reactions = st.session_state[f"reactions::{cid}"]
    st.caption(f"level: {'bar ' + str(bar) if bar is not None else 'not placed yet'}"
               + (f" · second: bar {second}" if second is not None else "")
               + (f" · reactions: {len(reactions)}" if reactions else ""))
    st.text_input("Note", key=note_key, placeholder="optional")
    st.button("Save and next", type="primary", width="stretch", disabled=bar is None,
              on_click=save, args=(candidate, len(order)))
    st.button("No level to point at", width="stretch", on_click=skip, args=(candidate, len(order)))
    st.button("Clear this chart", width="stretch", on_click=reset, args=(cid,))
    st.button("Back", width="stretch", disabled=index == 0, on_click=advance, args=(-1, len(order)))

with left:
    level_price = (lvl.price_at(candidate["candles"], bar, st.session_state[anchor_key])
                   if bar is not None else None)
    chart(candidate["candles"], level_price, reactions, key)

hit = clicked_bar(key)
if hit is not None and st.session_state.get(f"last::{cid}") != (mode, hit):
    st.session_state[f"last::{cid}"] = (mode, hit)
    if mode == "The level":
        st.session_state[f"level::{cid}"] = hit
    elif mode == "A second level":
        st.session_state[f"second::{cid}"] = hit
    elif hit in reactions:
        reactions.remove(hit)
    else:
        reactions.append(hit)
    st.rerun()
