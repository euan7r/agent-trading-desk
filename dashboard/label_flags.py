"""Label 4H flag candidates by eye, so the detector can be tuned to agree with Euan.

    streamlit run dashboard/label_flags.py

Blind on purpose: each chart shows about 80 four hour bars ending at the trigger candle,
with no pair name, no dates and nothing after the trigger. Prices are rescaled so the
window opens at 100, because the price level on its own would name the pair. Bear setups
are shown the way they happened; they are not flipped.

Two passes, chosen in the sidebar. **Label new ones** walks the candidates with no answer
yet. **Review answered** walks the ones already answered, for going back over them to tick
the three boxes; there **K** keeps the answer already given and saves only the ticks. Bear
setups are off by default, because they are the side Euan does not trade.

Read only, like the rest of `dashboard/`: it touches no broker and no order. Every answer
is written to `data/labels/flag_labels.csv` the moment it is given, so closing the tab
loses nothing and reopening it carries on where you left off.

Layout only. The candidates, the rescaling and the answers file live in `agent_desk/flags/`.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import streamlit as st
import streamlit.components.v1 as components

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from agent_desk.backtest.data import PAIRS  # noqa: E402
from agent_desk.flags import candidates as cand  # noqa: E402
from agent_desk.flags import labels as lbl  # noqa: E402
from agent_desk.flags.labels import ANSWERS, Label, LabelStore  # noqa: E402

CHART_TEMPLATE = Path(__file__).parent / "flag_chart.html"
CHART_HEIGHT = 520
SHORTCUTS = {"take": "T", "reject": "R", "unsure": "U"}

# The real files, unless the tests point somewhere else.
CANDIDATES = Path(os.environ["DESK_FLAG_CANDIDATES"]) if os.environ.get("DESK_FLAG_CANDIDATES") else None
LABELS = Path(os.environ.get("DESK_FLAG_LABELS") or lbl.LABELS_FILE)
ADDED = Path(os.environ.get("DESK_FLAG_ADDED") or lbl.ADDED_FILE)

st.set_page_config(page_title="Flag labelling", page_icon="🏳️", layout="wide")


def batch_files() -> list[Path]:
    """Every batch of candidates, first batch first. The tests may name one file or another folder."""
    if CANDIDATES is None:
        return cand.batches()
    return cand.batches(CANDIDATES) if CANDIDATES.is_dir() else [CANDIDATES]


@st.cache_data(show_spinner=False)
def load(stamps: tuple[tuple[str, float], ...]) -> dict:
    """All the batches as one set. The stamps are only there to retire the cache when a file changes."""
    return cand.read_all(files=[Path(name) for name, _ in stamps])


def store() -> LabelStore:
    return LabelStore(LABELS, ADDED)


def chart(bars: list[list[float]]) -> None:
    html = CHART_TEMPLATE.read_text(encoding="utf-8")
    html = html.replace("__BARS__", json.dumps(cand.rescale(bars))).replace("__HEIGHT__", str(CHART_HEIGHT))
    components.html(html, height=CHART_HEIGHT + 12)


def keyboard() -> None:
    """T, R, U, K and B press the matching button. Bound once on the parent page, never while typing."""
    components.html(
        """
<script>
(function () {
  const doc = window.parent.document;
  const KEYS = { t: "Take", r: "Reject", u: "Unsure", b: "Back", k: "Keep" };
  // Shared with the chart frame, which forwards the keys it swallows when it has focus.
  window.parent.__flagKey = function (key) {
    const want = KEYS[(key || "").toLowerCase()];
    if (!want) return false;
    for (const b of doc.querySelectorAll("button")) {
      if ((b.innerText || "").trim().startsWith(want)) { b.click(); return true; }
    }
    return false;
  };
  if (window.parent.__flagKeysBound) return;
  window.parent.__flagKeysBound = true;
  doc.addEventListener("keydown", (e) => {
    if (e.metaKey || e.ctrlKey || e.altKey) return;
    const el = doc.activeElement;
    if (el && (el.tagName === "INPUT" || el.tagName === "TEXTAREA" || el.isContentEditable)) return;
    if (window.parent.__flagKey(e.key)) e.preventDefault();
  });
})();
</script>
""",
        height=0,
    )


def seed_widgets(candidate: dict, prior: dict[str, str] | None) -> None:
    """Start the tick boxes and the note from the previous answer, so Back shows what was said."""
    for field in ("broke_level", "retest", "pin_at_end"):
        key = f"{field}::{candidate['id']}"
        if key not in st.session_state:
            st.session_state[key] = bool(prior and prior.get(field) == "true")
    note_key = f"note::{candidate['id']}"
    if note_key not in st.session_state:
        st.session_state[note_key] = (prior or {}).get("note", "")


def record(candidate: dict, answer: str | None, total: int, prior: dict[str, str] | None = None) -> None:
    """Save the ticks and the note, with `answer`, or with the one already given when it is None."""
    cid = candidate["id"]
    store().save(Label(
        candidate_id=cid, pair=candidate["pair"], direction=candidate["direction"],
        trigger_time=candidate["trigger_time"], answer=answer or (prior or {}).get("answer", "unsure"),
        broke_level=st.session_state.get(f"broke_level::{cid}", False),
        retest=st.session_state.get(f"retest::{cid}", False),
        pin_at_end=st.session_state.get(f"pin_at_end::{cid}", False),
        note=st.session_state.get(f"note::{cid}", "").strip(),
    ))
    st.session_state.index = min(st.session_state.index + 1, total)


def back() -> None:
    st.session_state.index = max(st.session_state.index - 1, 0)


def missed_form() -> None:
    with st.expander("Add a flag it missed"):
        with st.form("missed", clear_on_submit=True):
            cols = st.columns([1, 1, 2, 2])
            pair = cols[0].selectbox("Pair", PAIRS)
            direction = cols[1].selectbox("Direction", [cand.BULL, cand.BEAR])
            when = cols[2].text_input("Trigger candle, UK time", placeholder="2017-03-14 13:00")
            note = cols[3].text_input("Note", placeholder="optional")
            if st.form_submit_button("Add"):
                try:
                    row = store().add_missed(pair, direction, when, note)
                except ValueError:
                    st.error("That time did not parse. Use YYYY-MM-DD HH:MM, in UK time.")
                else:
                    st.success(f"Added {row['pair']} {row['direction']} at {row['trigger_uk']} UK "
                               f"({row['trigger_utc']}).")
        added = store().added()
        if added:
            st.caption(f"{len(added)} added so far, in data/labels/added_flags.csv.")


# ---------------------------------------------------------------- the page

files = [p for p in batch_files() if p.exists()]
if not files:
    st.error("No candidates in data/labels. Run: python scripts/find_flag_candidates.py")
    st.stop()

payload = load(tuple((str(p), p.stat().st_mtime) for p in files))
answers = store().read()

with st.sidebar:
    st.caption("What to look at")
    mode = lbl.REVIEW if st.radio("Pass", ["Label new ones", "Review answered"],
                                  label_visibility="collapsed") == "Review answered" else lbl.NEW
    bears = st.checkbox("Include bear setups", value=False,
                        help="Off by default: the short side is the one Euan does not trade.")

directions = (cand.BULL, cand.BEAR) if bears else (cand.BULL,)
candidates = lbl.queue(payload["candidates"], set(answers), mode, directions)
order = [c["id"] for c in candidates]

view = (mode, bears)  # a different pass is a different walk, so it starts at its own beginning
if st.session_state.get("view") != view:
    st.session_state.view = view
    st.session_state.index = 0 if mode == lbl.REVIEW else store().resume_at(order)

done = sum(1 for cid in order if cid in answers)
counts = store().counts()

st.title("Flag labelling")
st.caption(f"{len(order)} candidates in this pass · no pair, no dates, nothing after the trigger candle · "
           f"prices rescaled to 100 at the left edge · answers saved to data/labels/flag_labels.csv")
if not order:
    st.info("Nothing in this pass yet. Label some first, or turn the bear setups on.")
    missed_form()
    st.stop()
st.progress(done / len(order),
            text=f"{done} of {len(order)} answered — " + ", ".join(f"{counts[a]} {a}" for a in ANSWERS))

index = st.session_state.index
if index >= len(order):
    st.success("Nothing left in this pass. Tell Claude that labelling is done.")
    st.button("Back", on_click=back)
    missed_form()
    st.stop()

candidate = candidates[index]
prior = answers.get(candidate["id"])
seed_widgets(candidate, prior)

left, right = st.columns([3, 1])
with left:
    st.caption(f"Candidate {index + 1} of {len(order)}" + (f" · already answered: {prior['answer']}" if prior else ""))
    chart(candidate["candles"])

with right:
    st.subheader("Tick what you see on it" if mode == lbl.REVIEW else "Is this a flag you would take?")
    st.checkbox("Pole broke a level", key=f"broke_level::{candidate['id']}")
    st.checkbox("Retest of the level", key=f"retest::{candidate['id']}")
    st.checkbox("Pin at the end of the flag", key=f"pin_at_end::{candidate['id']}")
    st.text_input("Note", key=f"note::{candidate['id']}", placeholder="optional")
    if mode == lbl.REVIEW and prior:
        st.button(f"Keep {prior['answer']} (K)", key="btn::keep", width="stretch", type="primary",
                  on_click=record, args=(candidate, None, len(order), prior))
    for answer in ANSWERS:
        st.button(f"{answer.capitalize()} ({SHORTCUTS[answer]})", key=f"btn::{answer}", width="stretch",
                  type="primary" if answer == "take" and mode == lbl.NEW else "secondary",
                  on_click=record, args=(candidate, answer, len(order), prior))
    st.button("Back (B)", on_click=back, width="stretch", disabled=index == 0)

missed_form()
keyboard()
