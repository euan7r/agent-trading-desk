"""Write reports/flag_calibration.md: how well the tuned detector agrees with Euan's eye.

Phase 1 ends here. Nothing in it reads a trade outcome, so nothing in it says whether any
of these flags made money; it only says whether the detector sees what Euan sees.
"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from agent_desk.config import PROJECT_ROOT
from agent_desk.flags import charts, tune
from agent_desk.flags.detector import Params, detect
from agent_desk.flags.tune import Item, Score

REPORT = PROJECT_ROOT / "reports" / "flag_calibration.md"
NULL_RUNS = 1000
IMAGES = PROJECT_ROOT / "reports" / "flag_calibration"
EXAMPLES = 10


def _pct(x: float) -> str:
    return f"{x * 100:.0f}%"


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


def build(items: list[Item] | None = None, report: Path = REPORT, images: Path = IMAGES) -> Path:
    items = items if items is not None else tune.load_items()
    train, test = tune.split(items)
    ranked = tune.search(train)
    params, on_train = ranked[0]
    on_test = tune.evaluate(test, params)
    grid_size = len(ranked)

    takes = sum(1 for i in items if i.wanted)
    base = takes / len(items) if items else 0.0
    bulls = tune.always_take_bulls(train), tune.always_take_bulls(test)

    out: list[str] = []
    add = out.append

    add("# Flag calibration, phase 1\n")
    add(f"_Written {datetime.now(timezone.utc):%Y-%m-%d %H:%M} UTC. "
        "No trade outcome is used anywhere in this report._\n")

    add("## What this found\n")
    add(f"**The tuned detector does not reproduce Euan's eye.** Its correlation with his answers is "
        f"{on_train.mcc:+.2f} on the years it was tuned on and {on_test.mcc:+.2f} on the years held back, "
        "where 0 is guessing. It agrees with "
        f"{_pct(on_test.agreement)} of the held back answers, which is worse than simply rejecting every "
        f"candidate ({_pct(tune.always_reject(test).agreement)}), and it raises a false alarm on "
        f"{_pct(on_test.false_alarm_rate)} of the ones he rejected. Reshuffling his answers at random and "
        "searching the same grid does *better* than the real answers do, more often than not, which is the "
        "clearest way of saying the thresholds found nothing.\n")
    add(f"**One thing does predict his answers: direction.** Taking every bull candidate and rejecting every "
        f"bear one — not a flag rule at all — scores {bulls[0].mcc:+.2f} and {bulls[1].mcc:+.2f} on the two "
        f"periods, agreeing with {_pct(bulls[1].agreement)} of the held back answers. He took "
        f"{_pct(sum(1 for i in items if i.direction == 'bull' and i.wanted) / max(1, sum(1 for i in items if i.direction == 'bull')))} "
        f"of the bull candidates and "
        f"{_pct(sum(1 for i in items if i.direction == 'bear' and i.wanted) / max(1, sum(1 for i in items if i.direction == 'bear')))} "
        "of the bear ones. Whether that is a real asymmetry in how these setups look, or an artefact of the "
        "labelling, is the question to settle before any of this is backtested.\n")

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
    add("Tuning shape thresholds against these answers does not produce a detector worth backtesting: the best "
        "of 405 combinations is within noise of guessing, on both periods. Three things would change that, in "
        "the order I would do them:\n\n"
        "1. **Settle the direction question.** If bear flags genuinely look worse, the detector should be told "
        "so and measured separately per direction. If they do not, the labelling needs redoing before anything "
        "is built on it.\n"
        "2. **Use the tick boxes.** The level break and the retest are the parts of the playbook's flag that "
        "this report could not test at all. A second pass over the same 200 charts, ticking them, would say "
        "whether they are what separates a take from a reject.\n"
        "3. **Only then tune.** With a feature that actually separates the two, the same grid and the same "
        "held back years will mean something.\n")

    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text("\n".join(out) + "\n", encoding="utf-8")
    return report
