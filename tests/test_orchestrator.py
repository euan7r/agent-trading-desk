"""Full cycles with a scripted LLM, a synthetic feed and no network."""

from datetime import timedelta

import pytest

from agent_desk.config import Settings
from agent_desk.data import sample
from agent_desk.llm.fake import FakeLLM
from agent_desk.orchestrator import atr_levels, conviction_scale, round_units
from agent_desk.report import ERROR, NO_TRADE, NOT_EXECUTED, SKIPPED, TRADED, render
from agent_desk.risk import size_for_risk
from agent_desk.run import main, next_run
from agent_desk.schemas import GateOutcome, Quote, Side
from agent_desk.state import load_broker
from agent_desk.storage import EventLog
from tests import helpers as h

PAIRS = ["EUR_USD", "GBP_USD", "USD_JPY"]
Q = sample.quotes(PAIRS + ["GBP_JPY"], h.NOW)
MID = {p: q.mid for p, q in Q.items()}
RESEARCH = [h.submit(h.BRIEF)]


def macro(eur=("neutral", 0.3), gbp=("neutral", 0.3), jpy=("neutral", 0.3)):
    return h.submit(h.macro_views(EUR_USD=eur, GBP_USD=gbp, USD_JPY=jpy))


def neutral():
    return h.submit(h.technical("neutral"))


def by_pair(report):
    return {p.instrument: p for p in report.pairs}


# ---------------------------------------------------------------- sizing helpers


def test_conviction_scale():
    assert conviction_scale(0.55, 0.55, 0.5) == pytest.approx(0.5)
    assert conviction_scale(1.0, 0.55, 0.5) == pytest.approx(1.0)
    assert conviction_scale(0.775, 0.55, 0.5) == pytest.approx(0.75)
    assert conviction_scale(0.2, 0.55, 0.5) == 0.5 and conviction_scale(1.4, 0.55, 0.5) == 1.0


def test_round_units_only_rounds_down():
    assert round_units(12_999.9, 1000) == 12_000 and round_units(999, 1000) == 0 and round_units(-5, 1000) == 0


def test_atr_levels():
    assert atr_levels(Side.LONG, 1.10, 0.01, 1.5, 2.0) == pytest.approx((1.085, 1.13))
    assert atr_levels(Side.SHORT, 1.10, 0.01, 1.5, 2.0) == pytest.approx((1.115, 1.07))


# ---------------------------------------------------------------- the full cycle


def test_full_cycle_agree_macro_only_and_conflict(tmp_path):
    llm = FakeLLM(RESEARCH + [
        macro(eur=("long", 0.8), gbp=("short", 0.7), jpy=("long", 0.7)),
        # EUR_USD: both long → full size, Structurer sets levels
        h.submit(h.technical("long", MID["EUR_USD"])), h.submit(h.critique("proceed", 0.05)),
        h.submit(h.structure("long", MID["EUR_USD"]), tokens=(500, 100)), h.submit(h.review("approve")),
        # GBP_USD: macro short, technical neutral → half size, ATR levels, no Structurer call
        neutral(), h.submit(h.critique("proceed", 0.0)), h.submit(h.review("approve")),
        # USD_JPY: macro long vs technical short → conflict, nothing further
        h.submit(h.technical("short", MID["USD_JPY"], atr=1.0)),
    ])
    desk, log, feed = h.make_desk(llm, tmp_path)
    report = desk.run_cycle()
    out = by_pair(report)
    s = Settings()

    # EUR_USD: agreed, sized by code from the stop distance × gate × conviction
    eur = out["EUR_USD"]
    assert (eur.status, eur.gate.outcome, eur.levels_source) == (TRADED, GateOutcome.AGREE, "structurer")
    assert eur.conviction == pytest.approx((0.8 + 0.7) / 2 - 0.05)
    entry = Q["EUR_USD"].ask
    assert eur.proposal.entry_price == entry  # the live price, not the model's number
    conv = 1 / Q["GBP_USD"].mid
    base = size_for_risk(100_000, s.risk.max_risk_per_trade_pct, entry - eur.proposal.stop_loss, conv)
    assert eur.proposal.units == round_units(base * 1.0 * conviction_scale(0.70, 0.55, 0.5), 1000)
    assert eur.fill.units == eur.proposal.units and eur.fill.price == pytest.approx(entry + 0.2 * 0.0001)

    # GBP_USD: macro only → half size, levels from the ATR rules
    gbp = out["GBP_USD"]
    assert (gbp.status, gbp.gate.outcome, gbp.levels_source) == (TRADED, GateOutcome.MACRO_ONLY, "atr_rules")
    assert gbp.gate.size_multiplier == 0.5 and gbp.proposal.side is Side.SHORT
    assert gbp.proposal.reward_to_risk == pytest.approx(s.structure.atr_reward_multiple)
    dist = gbp.proposal.stop_loss - gbp.proposal.entry_price
    full = size_for_risk(report.equity_end.equity, 0.5, dist, 1.0)  # GBP_USD P&L is in USD → / GBP_USD
    assert 0 < gbp.proposal.units < 0.5 * full / Q["GBP_USD"].mid * 1.05 + 1000

    # USD_JPY: conflict, logged, no trade
    jpy = out["USD_JPY"]
    assert (jpy.status, jpy.stage, jpy.gate.outcome) == (NO_TRADE, "gate", GateOutcome.CONFLICT)
    assert jpy.critique is None and jpy.proposal is None

    assert llm._responses == type(llm._responses)()  # every scripted reply was used, no extra calls
    assert [c["model"] for c in llm.calls].count(s.llm.fast_model) == 1  # only the Structurer runs on the fast tier

    # the book, the log and the cost line
    assert {p.instrument for p in report.equity_end.positions} == {"EUR_USD", "GBP_USD"}
    types = [e["type"] for e in log.recent_events(limit=500)]
    for t in ("cycle_start", "agent_output", "gate", "trade_idea", "trade_proposal", "risk_verdict", "risk_review",
              "order", "fill", "pair_outcome", "cycle_report"):
        assert t in types, t
    assert types.count("gate") == 3 and types.count("fill") == 2
    assert all(e["run_id"] == report.run_id for e in log.recent_events(limit=500))
    assert len(log.raw_data(report.run_id, "calendar")) == 8 and log.raw_data(report.run_id, "news") == []
    assert len(log.equity_curve()) >= 2
    assert report.tokens_used == 9 * 1200 + 600
    assert report.cost_usd == pytest.approx((9 * 1000 + 500) / 1e6 * 2 + (9 * 200 + 100) / 1e6 * 10)
    assert report.cost_account == pytest.approx(report.cost_usd / Q["GBP_USD"].mid)
    assert {u["agent"]: u["calls"] for u in report.usage} == {
        "news_data_analyst": 1, "macro_analyst": 1, "technical_agent": 3, "devils_advocate": 2,
        "structurer": 1, "risk_officer": 2,
    }
    text = render(report)
    assert "FILLED long" in text and "conflict" in text and "MARKET CLOSED" not in text

    # restart: a new process sees the same book
    restored, day = load_broker(EventLog(tmp_path / "desk.db"), "GBP", 100_000)
    assert set(restored.positions) == {"EUR_USD", "GBP_USD"} and day == "2026-11-11"
    assert restored.positions["EUR_USD"].stop_loss == eur.proposal.stop_loss


def test_technical_alone_never_trades(tmp_path):
    llm = FakeLLM(RESEARCH + [macro(), h.submit(h.technical("long", MID["EUR_USD"])), neutral(), neutral()])
    desk, log, _ = h.make_desk(llm, tmp_path)
    out = by_pair(desk.run_cycle())
    assert out["EUR_USD"].gate.outcome is GateOutcome.TECHNICAL_ONLY and out["EUR_USD"].status == NO_TRADE
    assert out["GBP_USD"].gate.outcome is GateOutcome.NO_VIEW
    assert len(llm.calls) == 5 and not log.recent_events(type="fill")


@pytest.mark.parametrize("verdict,penalty,expect", [
    ("kill", 0.0, "killed"),
    ("proceed", 0.3, "below the desk minimum"),  # 0.8 → 0.5 < 0.55: the penalty alone ends it
])
def test_devils_advocate_can_stop_a_trade(tmp_path, verdict, penalty, expect):
    llm = FakeLLM(RESEARCH + [macro(eur=("long", 0.8)), neutral(), h.submit(h.critique(verdict, penalty)), neutral(), neutral()])
    desk, _, _ = h.make_desk(llm, tmp_path)
    eur = by_pair(desk.run_cycle())["EUR_USD"]
    assert (eur.status, eur.stage) == (NO_TRADE, "devils_advocate") and expect in eur.detail
    assert eur.proposal is None


def test_devils_advocate_reduce_halves_the_size(tmp_path):
    def run(verdict, sub):
        llm = FakeLLM(RESEARCH + [macro(eur=("long", 0.8)), neutral(), h.submit(h.critique(verdict, 0.0)),
                                  h.submit(h.review("approve")), neutral(), neutral()])
        (tmp_path / sub).mkdir()
        desk, _, _ = h.make_desk(llm, tmp_path / sub)
        return by_pair(desk.run_cycle())["EUR_USD"].proposal.units

    full, reduced = run("proceed", "a"), run("reduce", "b")
    assert reduced == pytest.approx(full / 2, abs=1000) and reduced < full


def test_structurer_wait_means_no_trade(tmp_path):
    llm = FakeLLM(RESEARCH + [macro(eur=("long", 0.8)), h.submit(h.technical("long", MID["EUR_USD"])), h.submit(h.critique()),
                              h.submit(h.structure("long", MID["EUR_USD"], action="wait")), neutral(), neutral()])
    desk, _, _ = h.make_desk(llm, tmp_path)
    eur = by_pair(desk.run_cycle())["EUR_USD"]
    assert (eur.status, eur.stage) == (NO_TRADE, "structure") and "waiting for entry" in eur.detail


def test_structurer_levels_on_the_wrong_side_fail_safely(tmp_path):
    wrong = h.structure("short", MID["EUR_USD"])  # short levels for a long idea
    llm = FakeLLM(RESEARCH + [macro(eur=("long", 0.8)), h.submit(h.technical("long", MID["EUR_USD"])), h.submit(h.critique()),
                              h.submit(wrong), neutral(), neutral()])
    desk, log, _ = h.make_desk(llm, tmp_path)
    eur = by_pair(desk.run_cycle())["EUR_USD"]
    assert (eur.status, eur.stage) == (ERROR, "structure") and not log.recent_events(type="fill")


def test_engine_rejection_is_final_and_skips_the_risk_officer(tmp_path):
    settings = Settings()
    settings.risk.min_reward_to_risk = 3.0  # the ATR rule only offers 2.0
    llm = FakeLLM(RESEARCH + [macro(eur=("long", 0.8)), neutral(), h.submit(h.critique()), neutral(), neutral()])
    desk, log, _ = h.make_desk(llm, tmp_path, settings=settings)
    eur = by_pair(desk.run_cycle())["EUR_USD"]
    assert (eur.status, eur.stage) == (NO_TRADE, "risk_engine") and "min_reward_to_risk" in eur.engine_verdict
    assert eur.review is None and not log.recent_events(type="fill")
    assert len(llm.calls) == 6  # no risk officer call was made


@pytest.mark.parametrize("decision,mult,status", [("reject", 0.0, NO_TRADE), ("reduce", 0.5, TRADED), ("reduce", 0.01, NO_TRADE)])
def test_risk_officer_can_only_shrink_or_stop(tmp_path, decision, mult, status):
    llm = FakeLLM(RESEARCH + [macro(eur=("long", 0.8)), neutral(), h.submit(h.critique("proceed", 0.0)),
                              h.submit(h.review(decision, mult)), neutral(), neutral()])
    desk, log, _ = h.make_desk(llm, tmp_path)
    eur = by_pair(desk.run_cycle())["EUR_USD"]
    assert eur.status == status
    proposed = log.recent_events(type="trade_proposal")[0]["payload"]["units"]
    if status == TRADED:
        assert eur.fill.units == round_units(proposed * 0.5, 1000) < proposed
    else:
        assert eur.stage == "risk_officer" and eur.fill is None


def test_risk_officer_sees_the_book_and_stacked_currency_exposure(tmp_path):
    llm = FakeLLM(RESEARCH + [
        macro(eur=("long", 0.8), jpy=("short", 0.8)),
        neutral(), h.submit(h.critique("proceed", 0.0)), h.submit(h.review("approve")),
        neutral(),
        neutral(), h.submit(h.critique("proceed", 0.0)), h.submit(h.review("approve")),
    ])
    desk, _, _ = h.make_desk(llm, tmp_path)
    report = desk.run_cycle()
    assert len(report.trades) == 2
    import json
    ctx = json.loads(llm.calls[-1]["messages"][0].content[0].text.partition("\n\nContext:\n")[2])
    assert ctx["book"]["positions"][0]["instrument"] == "EUR_USD"
    before, after = ctx["book"]["net_currency_exposure"], ctx["book"]["net_currency_exposure_after_trade"]
    assert before["USD"] < 0 and after["USD"] < before["USD"]  # long EUR_USD + short USD_JPY = short USD twice
    assert [e["ccy"] for e in ctx["events_next_24h"]] == ["USD"]


# ---------------------------------------------------------------- failure handling


def test_one_agent_failing_skips_that_pair_only(tmp_path):
    junk = h.submit({"bias": "sideways"})
    llm = FakeLLM(RESEARCH + [macro(eur=("long", 0.8), gbp=("short", 0.8)), junk, junk, junk,
                              neutral(), h.submit(h.critique("proceed", 0.0)), h.submit(h.review("approve")), neutral()])
    desk, log, _ = h.make_desk(llm, tmp_path)
    out = by_pair(desk.run_cycle())
    assert (out["EUR_USD"].status, out["EUR_USD"].stage) == (ERROR, "technical") and "AgentFailed" in out["EUR_USD"].detail
    assert out["GBP_USD"].status == TRADED and out["USD_JPY"].status == NO_TRADE
    assert log.recent_events(type="agent_error")


def test_research_failure_means_no_trades_but_the_cycle_completes(tmp_path):
    llm = FakeLLM(RESEARCH)  # the macro call finds no scripted reply and raises
    desk, log, _ = h.make_desk(llm, tmp_path)
    report = desk.run_cycle()
    assert all(p.status == SKIPPED and p.stage == "macro" for p in report.pairs)
    assert "Research failed at macro" in report.notes[0] and report.equity_end is not None
    assert log.recent_events(type="cycle_report")


def test_pair_without_market_data_is_isolated(tmp_path):
    settings = Settings()
    settings.universe.instruments = ["EUR_USD", "GBP_USD"]

    class Feed(h.SampleFeed):
        def get_candles(self, instrument, granularity="H1", count=100):
            return super().get_candles("BROKEN" if instrument == "EUR_USD" else instrument, granularity, count)

    llm = FakeLLM(RESEARCH + [h.submit(h.macro_views(GBP_USD=("neutral", 0.3))), neutral()])
    desk, _, _ = h.make_desk(llm, tmp_path, settings=settings, feed=Feed())
    out = by_pair(desk.run_cycle())
    assert (out["EUR_USD"].status, out["EUR_USD"].stage) == (ERROR, "market_data")
    assert out["GBP_USD"].status == NO_TRADE


def test_token_budget_stops_new_llm_calls(tmp_path):
    settings = Settings()
    settings.budget.max_tokens_per_cycle = 3000  # research (2 calls × 1,200) fits, one technical call tips it over
    llm = FakeLLM(RESEARCH + [macro(eur=("long", 0.8), gbp=("long", 0.8)), neutral(), h.submit(h.critique())] )
    desk, _, _ = h.make_desk(llm, tmp_path, settings=settings)
    report = desk.run_cycle()
    out = by_pair(report)
    assert len(llm.calls) == 3 and report.budget_hit and report.tokens_used == 3600
    assert out["EUR_USD"].status == SKIPPED and "budget" in out["EUR_USD"].detail
    assert out["GBP_USD"].status == SKIPPED and out["USD_JPY"].stage == "budget"
    assert "BUDGET HIT" in render(report)


def test_closed_market_runs_research_but_sends_no_orders(tmp_path):
    feed = h.SampleFeed(quote_time=h.NOW - timedelta(hours=20))  # weekend: last quote is Friday's close
    llm = FakeLLM(RESEARCH + [macro(eur=("long", 0.8)), neutral(), h.submit(h.critique("proceed", 0.0)),
                              h.submit(h.review("approve")), neutral(), neutral()])
    desk, log, _ = h.make_desk(llm, tmp_path, feed=feed)
    report = desk.run_cycle()
    eur = by_pair(report)["EUR_USD"]
    assert not report.market_open and (eur.status, eur.stage) == (NOT_EXECUTED, "execution")
    assert eur.proposal is not None and eur.fill is None
    assert not log.recent_events(type="fill") and report.equity_end.positions == []
    assert "MARKET CLOSED" in render(report)


# ---------------------------------------------------------------- across cycles


def test_open_position_is_left_alone_then_stopped_out_next_day(tmp_path):
    llm = FakeLLM(RESEARCH + [macro(eur=("long", 0.8)), neutral(), h.submit(h.critique("proceed", 0.0)),
                              h.submit(h.review("approve")), neutral(), neutral()])
    desk, log, _ = h.make_desk(llm, tmp_path)
    first = by_pair(desk.run_cycle())["EUR_USD"]
    stop = first.proposal.stop_loss
    log.close()

    # next day, a new process: price has fallen through the stop
    tomorrow = h.NOW + timedelta(days=1)

    class Gapped(h.SampleFeed):
        def get_quotes(self, instruments):
            quotes = super().get_quotes(instruments)
            quotes["EUR_USD"] = Quote(instrument="EUR_USD", bid=stop - 0.0010, ask=stop - 0.0009, time=tomorrow)
            return {k: q.model_copy(update={"time": tomorrow}) for k, q in quotes.items()}

    llm2 = FakeLLM(RESEARCH + [macro(gbp=("long", 0.8)), neutral(), neutral(), h.submit(h.critique("proceed", 0.0)),
                               h.submit(h.review("approve")), neutral()])
    desk2, log2, _ = h.make_desk(llm2, tmp_path, feed=Gapped(tomorrow), now=tomorrow)
    report = desk2.run_cycle()
    assert [(t.instrument, t.reason) for t in report.exits] == [("EUR_USD", "stop_loss")]
    assert report.exits[0].pnl < 0 and log2.closed_trades()[0]["proposal_id"] == first.proposal.id
    assert report.equity_start.balance == pytest.approx(100_000 + report.exits[0].pnl)
    assert report.equity_start.day_start_equity != 100_000  # the daily loss baseline rolled with the new day
    out = by_pair(report)
    assert out["EUR_USD"].status == NO_TRADE  # flat again, so it was assessed normally
    assert out["GBP_USD"].status == TRADED
    assert "EXITS" in render(report)

    # same day, third cycle: GBP_USD is open, so no agent time is spent on it
    llm3 = FakeLLM(RESEARCH + [macro(gbp=("long", 0.9)), neutral(), neutral()])
    desk3, _, _ = h.make_desk(llm3, tmp_path, feed=Gapped(tomorrow), now=tomorrow)
    third = by_pair(desk3.run_cycle())
    assert (third["GBP_USD"].status, third["GBP_USD"].stage) == (SKIPPED, "book")
    assert len(llm3.calls) == 4


def test_pairs_subset_and_unknown_pair(tmp_path):
    llm = FakeLLM(RESEARCH + [h.submit(h.macro_views(GBP_USD=("neutral", 0.3))), neutral()])
    desk, _, _ = h.make_desk(llm, tmp_path)
    report = desk.run_cycle(["gbp/usd"])
    assert [p.instrument for p in report.pairs] == ["GBP_USD"]
    with pytest.raises(ValueError, match="AUD_USD"):
        desk.run_cycle(["AUD_USD"])


# ---------------------------------------------------------------- CLI


def test_dry_run_cli_works_offline_with_no_keys(tmp_path, monkeypatch, capsys):
    import requests

    def no_network(*a, **k):
        raise AssertionError("dry run touched the network")

    monkeypatch.setattr(requests, "get", no_network)
    monkeypatch.setattr(requests.Session, "request", no_network)
    for key in ("ANTHROPIC_API_KEY", "OANDA_API_TOKEN", "OANDA_ACCOUNT_ID"):
        monkeypatch.setenv(key, "")
    cfg = tmp_path / "settings.toml"
    cfg.write_text(f'[storage]\ndb_path = "{(tmp_path / "desk.db").as_posix()}"\n'
                   f'dry_run_db_path = "{(tmp_path / "dry.db").as_posix()}"\n')

    assert main(["--once", "--dry-run", "--settings", str(cfg)]) == 0
    text = capsys.readouterr().out
    assert "DRY RUN" in text and "SAMPLE DATA" in text
    assert "EUR_USD: TRADED" in text and "GBP_USD: TRADED" in text and "USD_JPY: NO_TRADE at gate" in text
    assert "levels from structurer" in text and "levels from atr_rules" in text
    assert (tmp_path / "dry.db").exists() and not (tmp_path / "desk.db").exists()  # the real book is untouched

    # a second dry run starts from a clean book again
    assert main(["--once", "--dry-run", "--settings", str(cfg), "--pairs", "EUR_USD"]) == 0
    assert "EUR_USD: TRADED" in capsys.readouterr().out


def test_live_run_without_keys_stops_before_doing_anything(tmp_path, monkeypatch):
    for key in ("ANTHROPIC_API_KEY", "OANDA_API_TOKEN", "OANDA_ACCOUNT_ID"):
        monkeypatch.setenv(key, "")
    cfg = tmp_path / "settings.toml"
    cfg.write_text(f'[storage]\ndb_path = "{(tmp_path / "desk.db").as_posix()}"\n')
    with pytest.raises(SystemExit, match="OANDA"):
        main(["--once", "--settings", str(cfg)])


def test_next_run_is_new_york_open_on_a_weekday():
    from datetime import datetime, timezone

    s = Settings()
    sat = datetime(2026, 11, 14, 18, 52, tzinfo=timezone.utc)
    run = next_run(s, sat)
    assert (run.strftime("%a %H:%M"), run.utcoffset()) == ("Mon 08:00", timedelta(hours=-5))
    assert run.astimezone(timezone.utc).hour == 13  # 13:00 UK in winter
    s.schedule.run_time = "09:30"
    before_open = datetime(2026, 7, 15, 12, 0, tzinfo=timezone.utc)  # Wednesday 08:00 New York, summer
    assert next_run(s, before_open).astimezone(timezone.utc).strftime("%a %H:%M") == "Wed 13:30"
