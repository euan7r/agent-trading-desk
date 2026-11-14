"""Setup attribution: the stats, the storage, and the tags surviving a full cycle and an exit."""

import importlib.util
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from agent_desk import attribution as a
from agent_desk.data import sample
from agent_desk.llm.fake import FakeLLM
from agent_desk.report import NO_TRADE, TRADED, render
from agent_desk.schemas import ClosedTrade, GateOutcome, Quote, Setup, Side, TechnicalView
from agent_desk.state import load_broker
from agent_desk.storage import EventLog
from tests import helpers as h

PAIRS = ["EUR_USD", "GBP_USD", "USD_JPY"]
Q = sample.quotes(PAIRS + ["GBP_JPY"], h.NOW)
MID = {p: q.mid for p, q in Q.items()}
T0 = datetime(2026, 11, 2, 13, 0, tzinfo=timezone.utc)


def trade(setup, pnl, r, hours, **extra):
    return {"setup": setup, "pnl": pnl, "r_multiple": r, "opened_at": T0.isoformat(),
            "closed_at": (T0 + timedelta(hours=hours)).isoformat(), "gate_path": "agree",
            "advocate_reduced": 0, "officer_reduced": 0, **extra}


def view(setup, bias, status, stage):
    return {"setup": setup, "bias": bias, "status": status, "stage": stage}


TRADES = [
    trade("pin_bar_rejection", 400.0, 2.0, 24),
    trade("pin_bar_rejection", -200.0, -1.0, 12),
    trade("pin_bar_rejection", 300.0, 1.5, 60),
    trade("pin_bar_rejection", -100.0, None, 24),          # no stop recorded: left out of the R average
    trade("macro_only", -150.0, -1.0, 6, gate_path="macro_only", officer_reduced=1),
]


# ---------------------------------------------------------------- stats


def test_setup_stats_per_setup():
    stats = {s.setup: s for s in a.setup_stats(TRADES)}
    assert list(stats) == [s.value for s in Setup] + ["ALL"]  # every setup is listed, traded or not

    pin = stats["pin_bar_rejection"]
    assert (pin.trades, pin.win_rate, pin.total_pnl) == (4, 0.5, 400.0)
    assert pin.avg_r == pytest.approx((2.0 - 1.0 + 1.5) / 3)
    assert pin.expectancy == pytest.approx(0.5 * 350.0 - 0.5 * 150.0)  # win rate x avg win - loss rate x avg loss
    assert pin.expectancy == pytest.approx(pin.total_pnl / pin.trades)
    assert pin.avg_hold_hours == pytest.approx(30.0)

    macro = stats["macro_only"]
    assert (macro.trades, macro.win_rate, macro.avg_r, macro.expectancy) == (1, 0.0, -1.0, -150.0)
    empty = stats["fakeout"]
    assert (empty.trades, empty.win_rate, empty.avg_r, empty.expectancy, empty.total_pnl) == (0, None, None, None, 0.0)
    assert stats["ALL"].trades == 5 and stats["ALL"].total_pnl == pytest.approx(250.0)


def test_view_stats_count_appearances_and_where_they_were_filtered():
    views = [
        view("pin_bar_rejection", "long", "traded", "execution"),
        view("pin_bar_rejection", "long", "no_trade", "gate"),
        view("pin_bar_rejection", "short", "no_trade", "devils_advocate"),
        view("pin_bar_rejection", "neutral", "no_trade", "gate"),      # seen, but blocked by a do not trade rule
        view("fakeout", "neutral", "traded", "execution"),             # the trade was macro only, not a fakeout
        view("none", "neutral", "no_trade", "gate"),
    ]
    stats = {s.setup: s for s in a.view_stats(views)}
    assert "macro_only" not in stats
    pin = stats["pin_bar_rejection"]
    assert (pin.seen, pin.directional, pin.traded) == (4, 3, 1)
    assert pin.filtered_at == {"gate": 1, "devils_advocate": 1, "playbook rule": 1}
    assert (stats["fakeout"].seen, stats["fakeout"].traded) == (1, 0)
    assert stats["fakeout"].filtered_at == {"playbook rule": 1}
    assert stats["trend_continuation"].seen == 0 and stats["none"].seen == 1


def test_render_has_every_column_and_handles_an_empty_book():
    text = a.render(TRADES, [view("fakeout", "short", "no_trade", "risk_engine")], "GBP")
    for word in ("Trades", "Win %", "Avg R", "Expectancy", "Total P&L", "Avg hold", "pin_bar_rejection",
                 "macro_only", "by Risk Officer 1", "risk_engine 1", "30.0h", "ALL"):
        assert word.lstrip("+") in text, word
    assert "+0.83" in text  # pin bar average R
    empty = a.render([], [])
    assert "0 closed trade(s)" in empty and "trend_continuation" in empty


# ---------------------------------------------------------------- storage


def test_closed_trade_and_views_round_trip():
    log = EventLog(":memory:", run_id="r1")
    log.record_closed_trade(ClosedTrade(
        instrument="EUR_USD", side=Side.LONG, units=1000, entry_price=1.08, exit_price=1.09, pnl=8.0,
        reason="take_profit", opened_at=T0, setup=Setup.FAKEOUT, initial_risk=4.0, r_multiple=2.0,
        gate_path=GateOutcome.AGREE, conviction=0.7, officer_reduced=True,
    ))
    row = log.closed_trades()[0]
    assert (row["setup"], row["initial_risk"], row["r_multiple"], row["gate_path"], row["conviction"]) == (
        "fakeout", 4.0, 2.0, "agree", 0.7)
    assert (row["advocate_reduced"], row["officer_reduced"]) == (0, 1)

    tv = TechnicalView.model_validate({**h.technical("short", mid=1.08, setup="fakeout"), "instrument": "EUR_USD"})
    log.record_technical_view(tv, "conflict", "no_trade", "gate")
    v = log.technical_views()[0]
    assert (v["run_id"], v["instrument"], v["bias"], v["setup"], v["gate_outcome"], v["status"], v["stage"]) == (
        "r1", "EUR_USD", "short", "fakeout", "conflict", "no_trade", "gate")
    assert v["payload"]["reasoning"] == tv.reasoning


def test_database_from_before_attribution_is_migrated(tmp_path):
    path = tmp_path / "old.db"
    conn = sqlite3.connect(path)
    conn.execute(
        "CREATE TABLE closed_trades (id INTEGER PRIMARY KEY AUTOINCREMENT, instrument TEXT NOT NULL, side TEXT NOT NULL,"
        " units INTEGER NOT NULL, entry_price REAL NOT NULL, exit_price REAL NOT NULL, pnl REAL NOT NULL,"
        " reason TEXT NOT NULL, opened_at TEXT NOT NULL, closed_at TEXT NOT NULL, proposal_id TEXT)"
    )
    conn.execute("INSERT INTO closed_trades (instrument, side, units, entry_price, exit_price, pnl, reason, opened_at,"
                 " closed_at) VALUES ('EUR_USD', 'long', 1000, 1.08, 1.09, 8.0, 'take_profit', ?, ?)",
                 (T0.isoformat(), T0.isoformat()))
    conn.commit()
    conn.close()

    log = EventLog(path)
    log.record_closed_trade(ClosedTrade(
        instrument="GBP_USD", side=Side.SHORT, units=1000, entry_price=1.25, exit_price=1.26, pnl=-8.0,
        reason="stop_loss", opened_at=T0, setup=Setup.MACRO_ONLY, initial_risk=8.0, r_multiple=-1.0,
    ))
    old, new = sorted(log.closed_trades(), key=lambda r: r["id"])
    assert (old["setup"], old["r_multiple"], old["advocate_reduced"]) == ("none", None, 0)
    assert (new["setup"], new["r_multiple"]) == ("macro_only", -1.0)
    log.close()
    EventLog(path).close()  # opening it again is a no-op


# ---------------------------------------------------------------- end to end


def macro(eur=("neutral", 0.3), gbp=("neutral", 0.3), jpy=("neutral", 0.3)):
    return h.submit(h.macro_views(EUR_USD=eur, GBP_USD=gbp, USD_JPY=jpy))


def test_setup_is_attributed_from_view_to_closed_trade(tmp_path):
    llm = FakeLLM([h.submit(h.BRIEF), macro(eur=("long", 0.8), gbp=("short", 0.7), jpy=("long", 0.7)),
                   # EUR_USD: agreed pin bar; both the Devil's Advocate and the Risk Officer cut the size
                   h.submit(h.technical("long", MID["EUR_USD"], setup="pin_bar_rejection")),
                   h.submit(h.critique("reduce", 0.05)), h.submit(h.structure("long", MID["EUR_USD"])),
                   h.submit(h.review("reduce", 0.5)),
                   # GBP_USD: technical neutral, so the trade is macro only
                   h.submit(h.technical("neutral")), h.submit(h.critique("proceed", 0.0)), h.submit(h.review("approve")),
                   # USD_JPY: a fakeout short against a long macro view: conflict
                   h.submit(h.technical("short", MID["USD_JPY"], atr=1.0, setup="fakeout"))])
    desk, log, _ = h.make_desk(llm, tmp_path)
    report = desk.run_cycle()
    out = {p.instrument: p for p in report.pairs}
    eur, gbp = out["EUR_USD"], out["GBP_USD"]
    assert (eur.status, eur.setup, gbp.status, gbp.setup) == (TRADED, Setup.PIN_BAR_REJECTION, TRADED, Setup.MACRO_ONLY)
    assert out["USD_JPY"].status == NO_TRADE and "setup pin_bar_rejection" in eur.detail

    # the order event carries the tags
    order = next(e["payload"] for e in log.recent_events(limit=500, type="order") if e["payload"]["instrument"] == "EUR_USD")
    assert (order["setup"], order["gate_path"], order["advocate_reduced"], order["officer_reduced"]) == (
        "pin_bar_rejection", "agree", True, True)
    assert order["conviction"] == pytest.approx((0.8 + 0.7) / 2 - 0.05)

    # every technical view is logged, including the one the gate stopped
    views = {v["instrument"]: v for v in log.technical_views()}
    assert {k: (v["setup"], v["bias"], v["gate_outcome"], v["status"], v["stage"]) for k, v in views.items()} == {
        "EUR_USD": ("pin_bar_rejection", "long", "agree", "traded", "execution"),
        "GBP_USD": ("none", "neutral", "macro_only", "traded", "execution"),
        "USD_JPY": ("fakeout", "short", "conflict", "no_trade", "gate"),
    }
    assert all(v["run_id"] == report.run_id for v in views.values())
    log.close()

    # the book keeps the tags and the initial risk across a restart
    book, _ = load_broker(EventLog(tmp_path / "desk.db"), "GBP", 100_000)
    pos = book.positions["EUR_USD"]
    conv = 1 / Q["GBP_USD"].mid
    assert (pos.setup, pos.gate_path, pos.advocate_reduced, pos.officer_reduced) == (
        Setup.PIN_BAR_REJECTION, GateOutcome.AGREE, True, True)
    assert pos.initial_risk == pytest.approx((eur.fill.price - eur.proposal.stop_loss) * eur.fill.units * conv, rel=1e-3)
    assert pos.initial_risk < 0.005 * 100_000  # both cuts applied: well under the 0.5% full risk
    macro_pos = book.positions["GBP_USD"]
    assert (macro_pos.setup, macro_pos.gate_path, macro_pos.advocate_reduced, macro_pos.officer_reduced) == (
        Setup.MACRO_ONLY, GateOutcome.MACRO_ONLY, False, False)

    # next day EUR_USD gaps through its stop: the closed trade row has setup, risk and R
    tomorrow = h.NOW + timedelta(days=1)
    stop = eur.proposal.stop_loss

    class Gapped(h.SampleFeed):
        def get_quotes(self, instruments):
            quotes = super().get_quotes(instruments)
            quotes["EUR_USD"] = Quote(instrument="EUR_USD", bid=stop - 0.0010, ask=stop - 0.0009, time=tomorrow)
            return {k: q.model_copy(update={"time": tomorrow}) for k, q in quotes.items()}

    llm2 = FakeLLM([h.submit(h.BRIEF), macro(), h.submit(h.technical("neutral")), h.submit(h.technical("neutral"))])
    desk2, log2, _ = h.make_desk(llm2, tmp_path, feed=Gapped(tomorrow), now=tomorrow)
    report2 = desk2.run_cycle()
    assert [t.setup for t in report2.exits] == [Setup.PIN_BAR_REJECTION]
    row = log2.closed_trades()[0]
    assert (row["setup"], row["gate_path"], row["advocate_reduced"], row["officer_reduced"]) == (
        "pin_bar_rejection", "agree", 1, 1)
    assert row["conviction"] == pytest.approx(0.70)
    assert row["initial_risk"] == pytest.approx(pos.initial_risk)
    assert row["r_multiple"] == pytest.approx(row["pnl"] / row["initial_risk"])
    assert -1.3 < row["r_multiple"] < -1.0  # gapped ten pips past an eighty pip stop
    assert "R, setup pin_bar_rejection" in render(report2)

    text = a.render(log2.closed_trades(), log2.technical_views())
    assert "1 closed trade(s), 5 technical view(s)" in text
    log2.close()


def test_setup_report_script(tmp_path, capsys):
    path = Path(__file__).resolve().parent.parent / "scripts" / "setup_report.py"
    spec = importlib.util.spec_from_file_location("setup_report", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    assert module.main(["--db", str(tmp_path / "missing.db")]) == 1
    db = tmp_path / "desk.db"
    log = EventLog(db)
    log.record_closed_trade(ClosedTrade(
        instrument="EUR_USD", side=Side.LONG, units=1000, entry_price=1.08, exit_price=1.09, pnl=8.0,
        reason="take_profit", opened_at=T0, closed_at=T0 + timedelta(hours=5), setup=Setup.FAKEOUT,
        initial_risk=4.0, r_multiple=2.0, gate_path=GateOutcome.AGREE,
    ))
    log.close()
    capsys.readouterr()
    assert module.main(["--db", str(db)]) == 0
    printed = capsys.readouterr().out
    assert "SETUP REPORT  1 closed trade(s)" in printed and "+2.00" in printed and "5.0h" in printed
