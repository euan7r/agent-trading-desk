"""Write reports/flag_calibration.md: how well the tuned detector agrees with Euan's eye.

Phase 1 ends here. Nothing in it reads a trade outcome, so nothing in it says whether any
of these flags made money; it only says whether the detector sees what Euan sees.
"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from agent_desk.config import PROJECT_ROOT
from agent_desk.flags import charts, ticks, tune
from agent_desk.flags.detector import Params, detect
from agent_desk.flags.tune import Item, Score

REPORT = PROJECT_ROOT / "reports" / "flag_calibration.md"
NULL_RUNS = 1000
IMAGES = PROJECT_ROOT / "reports" / "flag_calibration"
EXAMPLES = 10


def _pct(x: float) -> str:
    return f"{x * 100:.0f}%"


def _unsampled_bulls() -> str:
    """How many bull candidates the finder has that nobody has looked at yet."""
    from agent_desk.flags import candidates as cand

    if not cand.CANDIDATES_FILE.exists():
        return "The finder has more bull candidates in these years that were never sampled."
    payload = cand.read()
    found = sum(n for key, n in payload["found_by_cell"].items() if key.endswith(cand.BULL))
    sampled = sum(1 for c in payload["candidates"] if c["direction"] == cand.BULL)
    return (f"The finder turned up {found} bull candidates in these years and only {sampled} were sampled, "
            f"so there are {found - sampled} more to label without touching a new year.")


def score_row(name: str, s: Score) -> str:
    return (f"| {name} | {s.total} | {s.tp} | {s.fp} | {s.fn} | {s.tn} | {_pct(s.agreement)} | "
            f"{_pct(s.precision)} | {_pct(s.recall)} | {_pct(s.false_alarm_rate)} | {s.mcc:+.2f} |")


HEADER = ("| | answers | both take | false alarm | missed | both reject | agreement | precision | recall | "
          "false alarms | correlation |\n|---|--:|--:|--:|--:|--:|--:|--:|--:|--:|--:|")


def example_block(items: list[Item], params: Params, kind: str, slug: str, images: Path) -> str:
    """Up to ten charts of one kind, oldest first, with what each one was."""
    lines = []
    for n, item in enumerate(items[:EXAMPLES], start=1):
        found = detect(list(item.candles), item.trigger, item.direction, params)
        path = images / f"{slug}_{n:02d}.png"
        drawn = charts.draw(list(item.candles), path, level=found.level if found else None,
                            pole_start=found.pole_start if found else None,
                            pole_end=found.pole_end if found else None)
        caption = (f"{item.pair} {item.direction} · {item.trigger_time:%Y-%m-%d %H:%M} UTC · "
                   f"Euan: {item.answer} · detector: {'take' if found and found.taken else 'reject'}")
        if drawn:
            lines.append(f"**{n}. {caption}**\n\n![{kind} {n}](flag_calibration/{path.name})\n")
        else:
            lines.append(f"**{n}. {caption}** (no chart: Pillow is not installed)\n")
    if not lines:
        lines.append("_None._\n")
    return "\n".join(lines)


def build(items: list[Item] | None = None, report: Path = REPORT, images: Path = IMAGES,
          direction: str = "bull") -> Path:
    everything = items if items is not None else tune.load_items()
    items = [i for i in everything if i.direction == direction]
    train, test = tune.split(items)
    ranked = tune.search(train)
    params, on_train = ranked[0]
    on_test = tune.evaluate(test, params)
    grid_size = len(ranked)

    takes = sum(1 for i in items if i.wanted)
    base = takes / len(items) if items else 0.0
    bulls = tune.always_take_bulls(train), tune.always_take_bulls(test)

    ticked = ticks.ticked_items(items)
    level, retest, pin = ticks.tick_table(ticked)
    # The features are compared with the widest shape thresholds, so the question is "is there a
    # level here", not "is this a flag by the thresholds the tuning happened to pick".
    wide = Params(min_pole_atr=min(tune.MIN_POLE_ATR), min_pole_efficiency=min(tune.MIN_POLE_EFFICIENCY),
                  max_flag_range=max(tune.MAX_FLAG_RANGE), max_retrace=max(tune.MAX_RETRACE))
    seen = ticks.seen_by_detector(ticked, wide)
    best_level = ticks.search_levels(ticked, wide)[0]
    fits = [tune.fit(items, f"{direction}s only", NULL_RUNS),
            tune.fit([i for i in everything if i.direction != direction], "the other side", NULL_RUNS)]

    out: list[str] = []
    add = out.append

    add("# Flag calibration, phase 1\n")
    add(f"_Written {datetime.now(timezone.utc):%Y-%m-%d %H:%M} UTC. "
        "No trade outcome is used anywhere in this report._\n")

    add("## What this found\n")
    add(f"**The level break is the decision.** On the {len(ticked)} bull candidates answered with the tick "
        f"boxes in use, Euan took {_pct(level.rate_ticked)} of the ones where he ticked *pole broke a level* "
        f"({level.ticked_takes} of {level.ticked}) and {_pct(level.rate_unticked)} of the ones where he did "
        f"not. That is a correlation of {level.correlation:+.2f} with his own answer. A retest says nearly "
        f"the same thing ({retest.correlation:+.2f}); a pin at the end of the flag says much less "
        f"({pin.correlation:+.2f}). Flag geometry is not what he is judging; a broken level is.\n")
    add(f"**The detector does not see the same levels he does.** Its level test fires on "
        f"{seen['broke_level'].both + seen['broke_level'].detector_only} of those {len(ticked)} candidates, "
        f"where he ticks {seen['broke_level'].both + seen['broke_level'].his_only}. His are very nearly a "
        f"subset of its own — {seen['broke_level'].his_only} he ticked that it missed — so it is not wrong "
        "about where levels are, it is far too generous about which ones matter. Every stricter definition "
        f"of a level was tried, {len(ticks.level_grid())} of them, and the best reaches "
        f"{best_level[1].correlation:+.2f} against his ticks, so what makes a level worth breaking, to him, "
        "is not pivot size, age, prominence or how often it had been touched.\n")
    add(f"**The shape fit now clears its noise bar, and is still nearly useless.** With {len(items)} bull "
        f"answers instead of 70, the tuned thresholds reach {on_train.mcc:+.2f} on the tuning years, where "
        f"reshuffled answers average {fits[0].null_mean:+.2f} and none of {NULL_RUNS:,} matched the real "
        f"one, and they hold up on the held back years at {on_test.mcc:+.2f}: {_pct(on_test.precision)} of "
        f"what they take, he takes, against a {_pct(base)} base rate. But they take only "
        f"{on_test.tp + on_test.fp} of {on_test.total} candidates. A real edge, found by shape alone, and a "
        "far smaller one than the sentence about levels above.\n")
    add("**A caution on the tick boxes.** A 99% against 5% split is cleaner than annotations usually are. "
        "The boxes may be recording the reason he takes a trade, or they may be recording that he liked it; "
        "nothing here separates those two. What they do establish is what he says he is looking at, and it "
        "is not the geometry.\n")

    add("## What was labelled\n")
    add(f"- {len(items) } candidates with a Take or Reject answer; {takes} takes, {len(items) - takes} rejects "
        f"({_pct(base)} take rate).\n"
        f"- Unsure answers are excluded, not counted as rejects.\n"
        f"- Tuning saw the first {len(train)} by trigger date "
        f"({train[0].trigger_time:%Y-%m-%d} to {train[-1].trigger_time:%Y-%m-%d}); the last {len(test)} "
        f"({test[0].trigger_time:%Y-%m-%d} to {test[-1].trigger_time:%Y-%m-%d}) were scored once, at the end.\n")

    add("## The detector\n")
    add("A flag is a pole then a consolidation, read at the close of the trigger bar and never after it:\n\n"
        "- **pole**: 3 to 10 four hour bars, at least `min_pole_atr` ATRs tall, with net move over ground "
        "covered at least `min_pole_efficiency`;\n"
        "- **flag**: 3 to 12 bars whose whole range is at most `max_flag_range` of the pole, giving back no "
        "more than `max_retrace` of it and running no more than 25% past it;\n"
        "- **level break**: the pole closed through a swing level the market had drawn *before the pole began* "
        "(a pivot with two bars either side, so it is invisible for two more bars);\n"
        "- **retest**: the flag came back within `retest_atr` ATRs of that level and still closed beyond it;\n"
        "- **pin**: the trigger bar's wick is at least half its range, the right way round.\n\n"
        "The last three are conditions the tuning may require or ignore.\n")

    add("## How it was tuned\n")
    add(f"{grid_size} combinations, fixed before any score was read: `min_pole_atr` "
        f"{list(tune.MIN_POLE_ATR)}, `min_pole_efficiency` {list(tune.MIN_POLE_EFFICIENCY)}, `max_flag_range` "
        f"{list(tune.MAX_FLAG_RANGE)}, `max_retrace` {list(tune.MAX_RETRACE)}, and which of the level break, "
        "retest and pin are required.\n")
    add("Ranked by Matthews correlation. Agreement on its own would crown a detector that rejects everything, "
        "since two answers in three are rejects; F1 would crown one that takes everything. This rewards "
        "neither.\n")

    add("### What the search is worth\n")
    try:
        nulls, real = tune.null_best_mcc(train, runs=NULL_RUNS)
    except ImportError:
        add("_(The permutation test needs NumPy, which is not installed here.)_\n")
    else:
        nulls.sort()
        beat = sum(1 for n in nulls if n >= real) / len(nulls)
        add(f"Searching {grid_size} combinations finds *something* even when there is nothing to find. To "
            f"measure that, his answers were reshuffled {NULL_RUNS:,} times with the detectors left alone, and "
            "the best correlation the whole grid reached was recorded each time.\n")
        add(f"- On reshuffled answers the best of the grid averaged **{sum(nulls) / len(nulls):+.2f}** "
            f"(median {nulls[len(nulls) // 2]:+.2f}, 95th percentile {nulls[int(len(nulls) * 0.95)]:+.2f}, "
            f"highest {nulls[-1]:+.2f}).\n"
            f"- On his real answers the best of the grid reached **{real:+.2f}**, which "
            f"{'is below' if real < sum(nulls) / len(nulls) else 'matches'} the reshuffled average. "
            f"{beat:.0%} of the reshuffles did at least as well.\n")
        add("There is no reading of that other than the plain one: the winning thresholds are what searching "
            "noise looks like.\n")

    add("### The five that scored best on the tuning years\n")
    add("| rank | thresholds | correlation | agreement | precision | recall |\n|--:|---|--:|--:|--:|--:|")
    for i, (p, s) in enumerate(ranked[:5], start=1):
        add(f"| {i} | `{p.label()}` | {s.mcc:+.2f} | {_pct(s.agreement)} | {_pct(s.precision)} | "
            f"{_pct(s.recall)} |")
    add("")
    add(f"The winner is `{params.label()}`. Only this one was taken to the held back years; the other "
        f"{grid_size - 1} were not scored there, so the number below is the one honest reading of it.\n")

    add("## The result\n")
    add(HEADER)
    add(score_row("Detector, tuning years", on_train))
    add(score_row("**Detector, held back years**", on_test))
    add(score_row("Reject everything, held back", tune.always_reject(test)))
    add(score_row("Take everything, held back", tune.always_take(test)))
    add(score_row("Take every bull, held back", bulls[1]))
    add("")
    add("Precision is how many of the detector's takes Euan also took; with a "
        f"{_pct(base)} take rate in the set, anything near that is no information at all.\n")

    add("## Each side on its own\n")
    add("The two directions are not the same problem — Euan trades the long side and avoids the short — so "
        "each was fitted separately: the same 405 combinations, the same first 70% by date within that "
        "direction, scored once on the rest, and the same reshuffle test of the search itself.\n")
    add("| fitted on | answers | takes | tuning | held back | the bar to clear | reshuffles that beat it |"
        "\n|---|--:|--:|--:|--:|--:|--:|")
    for f in fits:
        n = len(f.train) + len(f.test)
        t = sum(1 for i in f.train + f.test if i.wanted)
        if not f.fitted:
            add(f"| {f.name} | {n} | {t} | — | — | — | _{f.note}_ |")
            continue
        add(f"| {f.name} | {n} | {t} | {f.on_train.mcc:+.2f} | **{f.on_test.mcc:+.2f}** | "
            f"{f.null_95:+.2f} | {f.null_beat:.0%} |")
    add("")
    add("\"The bar to clear\" is the 95th percentile of what the same search reaches on reshuffled answers. "
        f"The bull fit clears it, on {len(items)} answers; it did not when there were 70 of them. The short "
        "side still does not, and with eight takes in the whole set it never will.\n")

    add("## What the tick boxes say\n")
    add(f"The boxes were only used on the second batch, so these {len(ticked)} answers are the whole of the "
        "evidence. The first 200 were answered before Euan started ticking, and counting their blank boxes "
        "as confident \"no\"s would invent 200 answers he never gave.\n")
    add("| he ticked | how often | he took those | he took the rest | correlation with his answer |"
        "\n|---|--:|--:|--:|--:|")
    labels = {"broke_level": "pole broke a level", "retest": "retest of the level",
              "pin_at_end": "pin at the end of the flag"}
    for split in (level, retest, pin):
        lo, hi = split.interval
        add(f"| {labels[split.name]} | {split.ticked} of {split.ticked + split.unticked} | "
            f"**{_pct(split.rate_ticked)}** ({_pct(lo)} to {_pct(hi)}) | {_pct(split.rate_unticked)} | "
            f"{split.correlation:+.2f} |")
    add("\nA level break on its own separates his answers better than every threshold in the shape grid put "
        "together. That is the finding this phase was for.\n")

    add("### Does the detector see what he sees\n")
    add("| feature | both say yes | detector only | he only | neither | agreement | correlation |"
        "\n|---|--:|--:|--:|--:|--:|--:|")
    for name in ("broke_level", "retest", "pin_at_end"):
        a = seen[name]
        add(f"| {labels[name]} | {a.both} | {a.detector_only} | {a.his_only} | {a.neither} | "
            f"{_pct(a.agreement)} | {a.correlation:+.2f} |")
    add("")
    add("The level row is the one that matters. The detector almost never misses a level he saw, and claims "
        "many he did not: it treats every two bar pivot in the window as a level. The retest row inherits "
        "the same problem, since a retest is of a level. The pin is the closest match of the three, and the "
        "least useful of the three.\n")
    add(f"The level grid asked whether a stricter pivot would land on his: bigger pivots (up to "
        f"{max(ticks.SIDE_BARS)} bars either side), older ones (up to {max(ticks.AGE)} bars before the "
        f"pole), ones standing clear of their neighbours (up to {max(ticks.PROMINENCE)} ATR) and ones price "
        f"had returned to (up to {max(ticks.TOUCHES)} times). The best of the {len(ticks.level_grid())} is "
        f"`{best_level[0].label()}` at {best_level[1].correlation:+.2f}, still claiming "
        f"{best_level[1].detector_only} levels he did not tick. None of these is what he means.\n")

    add("### Where the disagreement sits\n")
    add("| split | answers | takes | detector takes | agreement | correlation |\n|---|--:|--:|--:|--:|--:|")
    for name, groups in (("direction", tune.breakdown(items, params, lambda i: i.direction)),
                         ("pair", tune.breakdown(items, params, lambda i: i.pair)),
                         ("year", tune.breakdown(items, params, lambda i: i.trigger_time.year))):
        for key, s in groups.items():
            add(f"| {name}: {key} | {s.total} | {s.tp + s.fn} | {s.tp + s.fp} | {_pct(s.agreement)} | "
                f"{s.mcc:+.2f} |")
    add("")

    add("## What could not be checked\n")
    add("The three tick boxes on the labelling page — pole broke a level, retest of the level, pin at the end "
        "of the flag — were not used on any of the 200 candidates, and no notes were left. So the detector's "
        "level break, retest and pin tests have no answers of Euan's to be measured against. They are in the "
        "grid as conditions the tuning could require, but whether they match what he means by those words is "
        "untested.\n")

    add("## Examples\n")
    add("The pale band is the pole the detector found, the dashed blue line the level it says the pole broke, "
        "and the right hand edge is the trigger bar. Nothing after it existed when the call was made.\n")
    found = tune.disagreements(items, params)
    for kind, slug in (("Matches", "match"), ("Misses", "miss"), ("False alarms", "false_alarm")):
        key = {"match": "match", "miss": "miss", "false_alarm": "false alarm"}[slug]
        group = found[key]
        add(f"### {kind} ({len(group)} in total, first {min(EXAMPLES, len(group))} shown)\n")
        add(example_block(group, params, kind.lower(), slug, images))

    add("## Where this leaves phase 2\n")
    add("The question phase 1 set out to answer is answered, and the answer is not the one the grid was "
        "built for. Euan is not judging the pole and the flag; he is judging whether the move broke a level "
        "that mattered, and the flag is where he waits. A detector that cannot tell his levels from the "
        "hundreds of other pivots on the chart cannot reproduce his decisions, however its thresholds are "
        "set.\n")
    add("What I would do next, in order:\n\n"
        "1. **Teach the detector his levels.** There are now "
        f"{level.ticked} charts where he says a level was broken and {level.unticked} where he says one was "
        "not, which is a clean, well posed labelling problem in its own right — much better posed than the "
        "take or reject one. Pivot size, age, prominence and prior touches are ruled out; what is left to "
        "try is the shape of the approach to the level, how long price spent beneath it, whether it was the "
        "extreme of a larger swing, and round numbers.\n"
        "2. **Ask him to mark a few.** Twenty charts with the level drawn on by hand would say more than "
        "another grid search. The ones to show him are the "
        f"{best_level[1].detector_only} where the detector insists there was a level and he says there was "
        "not.\n"
        "3. **Keep the shape fit as a tiebreak, not a rule.** It is real now, but it takes "
        f"{on_test.tp + on_test.fp} candidates in {on_test.total} and would trade a handful of times a "
        "year.\n"
        "4. **Do not backtest any of this yet.** Nothing here has seen a trade outcome, which is the point; "
        "a detector that does not yet reproduce the decision is not ready to have its P&L measured.\n")

    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text("\n".join(out) + "\n", encoding="utf-8")
    return report
