"""See what happened next to every chart you judged, and say what you make of it.

    streamlit run dashboard/review_outcomes.py

Each chart is the 80 bars you were shown, then a divider, then the ten 4 hour candles that
followed, drawn paler. The entry, stop and target lines are the trade the eye test simulated, and
the result is the R multiple it came out at. Worst trades first, because those are the ones worth
looking at.

Not blind: the pair, the dates and the real prices are all shown. The experiment that needed
blindness is over, and this one is about learning what the blindness hid.

Read only. Your verdicts go to `data/labels/review_notes.csv`. Layout only: the trades, the
forward bars and the file live in `agent_desk/flags/hindsight.py` and `agent_desk/backtest/`.
"""

from __future__ import annotations

import os
import sys
from datetime import date
from pathlib import Path
from zoneinfo import ZoneInfo

import altair as alt
import pandas as pd
import streamlit as st

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from agent_desk.backtest.data import PAIRS, History  # noqa: E402
from agent_desk.config import load_settings  # noqa: E402
from agent_desk.flags import hindsight as hs  # noqa: E402
from agent_desk.flags import tune  # noqa: E402

UK = ZoneInfo("Europe/London")
NOTES = Path(os.environ.get("DESK_FLAG_REVIEW") or hs.NOTES_FILE)
HEIGHT = 520
SHOWN_BARS = 50  # of the 80 you saw, the last 50 keep the forward candles readable

st.set_page_config(page_title="What happened next", page_icon="🔎", layout="wide")


@st.cache_resource(show_spinner="Loading candles…")
def reviews(answer: str, target_r: float, stop_atr: float) -> list[hs.Review]:
    settings = load_settings()
    history = History.open()
    h4 = {p: history.bars(p, "H4", date(2014, 1, 1)) for p in PAIRS}
    h1 = {p: history.bars(p, "H1", date(2014, 1, 1)) for p in PAIRS}
    items = [i for i in tune.load_items() if i.direction == "bull" and i.answer == answer]
    return hs.build(items, h4, h1, settings, target_r, stop_atr)


def store() -> hs.NoteStore:
    return hs.NoteStore(NOTES)


def chart(review: hs.Review):
    """The window you saw, then the ten candles that followed, with the trade drawn on."""
    seen = list(review.item.candles)[-SHOWN_BARS:]
    rows = []
    for i, c in enumerate(seen):
        rows.append({"i": i, "open": c.open, "high": c.high, "low": c.low, "close": c.close,
                     "phase": "what you saw", "up": "up" if c.close >= c.open else "down"})
    for j, c in enumerate(review.forward):
        rows.append({"i": len(seen) + j, "open": c.open, "high": c.high, "low": c.low, "close": c.close,
                     "phase": "what happened next", "up": "up" if c.close >= c.open else "down"})
    frame = pd.DataFrame(rows)
    axis = alt.Axis(title=None, labels=False, ticks=False, domain=False)
    base = alt.Chart(frame).encode(x=alt.X("i:O", axis=axis))
    colour = alt.Color("up:N", scale=alt.Scale(domain=["up", "down"], range=["#16a34a", "#dc2626"]),
                       legend=None)
    opacity = alt.Opacity("phase:N", scale=alt.Scale(domain=["what you saw", "what happened next"],
                                                     range=[1.0, 0.45]), legend=None)
    wick = base.mark_rule().encode(y=alt.Y("low:Q", scale=alt.Scale(zero=False), title=None),
                                   y2="high:Q", color=colour, opacity=opacity)
    body = base.mark_bar(size=7).encode(y="open:Q", y2="close:Q", color=colour, opacity=opacity)
    lines = pd.DataFrame([{"y": review.done.entry, "what": "entry"},
                          {"y": review.done.stop, "what": "stop"},
                          {"y": review.done.target, "what": "target"}])
    rules = alt.Chart(lines).mark_rule(size=2).encode(
        y="y:Q", color=alt.Color("what:N", scale=alt.Scale(
            domain=["entry", "stop", "target"], range=["#2563eb", "#dc2626", "#16a34a"]),
            legend=alt.Legend(title=None, orient="top")))
    return st.altair_chart(alt.layer(wick, body, rules).properties(height=HEIGHT), width="stretch")


def advance(step: int, total: int) -> None:
    st.session_state.index = min(max(st.session_state.index + step, 0), total)


def save(review: hs.Review, verdict: str, total: int) -> None:
    store().save(review, verdict, st.session_state.get(f"note::{review.id}", "").strip())
    advance(1, total)


# ---------------------------------------------------------------- the page

with st.sidebar:
    st.caption("What to look at")
    answer = st.radio("Your call was", ["take", "reject"], help="Start with the takes that lost.")
    target_r = st.select_slider("Target", options=[1.5, 2.0, 3.0, 4.0], value=3.0)
    stop_atr = st.select_slider("Stop, ATR under the flag", options=[0.5, 1.0, 1.5], value=0.5)
    only_losers = st.checkbox("Only the ones that lost", value=True)

rows = reviews(answer, target_r, stop_atr)
if only_losers:
    rows = [r for r in rows if not r.won]
order = [r.id for r in rows]

st.title("What happened next")
if not order:
    st.info("Nothing to review with these settings.")
    st.stop()

if st.session_state.get("view") != (answer, target_r, stop_atr, only_losers):
    st.session_state.view = (answer, target_r, stop_atr, only_losers)
    st.session_state.index = store().resume_at(order)

index = min(st.session_state.get("index", 0), len(order))
done = len(set(order) & set(store().read()))
tally = store().tally()
st.progress(done / len(order), text=f"{done} of {len(order)} reviewed — "
            + ", ".join(f"{n} {v}" for v, n in tally.items() if n))

if index >= len(order):
    st.success("Every one of these has a verdict.")
    st.button("Back", on_click=advance, args=(-1, len(order)))
    st.stop()

review = rows[index]
left, right = st.columns([3, 1])
with right:
    st.subheader(f"{index + 1} of {len(order)}")
    st.metric("Result", f"{review.done.r_multiple:+.2f}R", review.done.reason.replace("_", " "))
    st.caption(f"{review.item.pair} · you said **{review.item.answer}** · entered "
               f"{review.done.entry_time.astimezone(UK):%Y-%m-%d %H:%M} UK · closed "
               f"{review.done.exit_time.astimezone(UK):%Y-%m-%d %H:%M}")
    st.text_input("Note", key=f"note::{review.id}", placeholder="what do you see now?")
    st.caption("Why did it go that way?")
    for verdict, blurb in hs.VERDICTS.items():
        st.button(verdict.capitalize(), help=blurb, width="stretch",
                  on_click=save, args=(review, verdict, len(order)))
    st.button("Back", width="stretch", disabled=index == 0, on_click=advance, args=(-1, len(order)))

with left:
    st.caption("Solid candles are what you were shown. Pale ones are the ten 4 hour candles after your "
               "entry. Blue is the entry, red the stop, green the target.")
    chart(review)
