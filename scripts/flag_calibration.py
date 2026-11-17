"""Tune the strict flag detector against Euan's answers and write the calibration report.

    python scripts/flag_calibration.py      # writes reports/flag_calibration.md and its charts

Phase 1 of the flag study: no trade outcome is read.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from agent_desk.flags import report, tune  # noqa: E402


def main() -> int:
    items = tune.load_items()
    if not items:
        print("No answers in data/labels/flag_labels.csv. Label some first: "
              "streamlit run dashboard/label_flags.py")
        return 1
    train, test = tune.split(items)
    params, on_train = tune.search(train)[0]
    on_test = tune.evaluate(test, params)
    print(f"{len(items)} answers ({sum(i.wanted for i in items)} takes), {len(train)} tuning, {len(test)} held back")
    print(f"best of {len(tune.grid())}: {params.label()}")
    for name, s in (("tuning years", on_train), ("held back  ", on_test)):
        print(f"  {name}: correlation {s.mcc:+.2f}  agreement {s.agreement:.0%}  "
              f"precision {s.precision:.0%}  recall {s.recall:.0%}  false alarms {s.false_alarm_rate:.0%}")
    print(f"  take every bull: correlation {tune.always_take_bulls(test).mcc:+.2f} on the held back years")
    path = report.build(items)
    print(f"written to {path.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
