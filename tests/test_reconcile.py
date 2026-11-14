"""Reconciliation against a fake OANDA account, and full cycles with mirroring on. No network."""

from datetime import timedelta

import pytest

from agent_desk.broker import PaperBroker
from agent_desk.config import Settings
from agent_desk.data import sample
from agent_desk.llm.fake import FakeLLM
from agent_desk.reconcile import reconcile
from agent_desk.report import NO_TRADE, NOT_EXECUTED, TRADED, render
from agent_desk.schemas import GateOutcome, Order, Quote, Setup, Side
from agent_desk.state import load_broker
from agent_desk.storage import EventLog
from tests import helpers as h

PAIRS = ["EUR_USD", "GBP_USD", "USD_JPY"]
Q = sample.quotes(PAIRS + ["GBP_JPY"], h.NOW)
MID = {p: q.mid for p, q in Q.items()}


def kinds(result):
    return [f.kind for f in result.flags]


def mirrored_long(broker, venue, quotes, **tags):
    """Open EUR_USD long on the fake venue and book OANDA's fill, as the orchestrator does."""
    order = Order(instrument="EUR_USD", side=Side.LONG, units=10_000, stop_loss=1.0780, take_profit=1.0850,
                  proposal_id="prop_1", setup=Setup.PIN_BAR_REJECTION, gate_path=GateOutcome.AGREE, conviction=0.72, **tags)
    trade = venue.place_market_order("EUR_USD", 10_000, 1.0780, 1.0850, "prop_1")
    broker.execute(order, quotes, price=trade.price, oanda_trade_id=trade.id)
    return trade


@pytest.fixture
def book(quotes):
    return PaperBroker("GBP", 100_000), h.FakeOanda(quotes)


# ---------------------------------------------------------------- reconcile()


def test_matching_book_raises_no_flags(book, quotes):
    broker, venue = book
    mirrored_long(broker, venue, quotes)
    result = reconcile(broker, venue, "GBP")
    assert result.ok and result.flags == [] and result.closed == []
    assert broker.positions["EUR_USD"].oanda_trade_id == "101"


def test_trade_stopped_on_oanda_is_closed_in_the_book_with_attribution(book, quotes):
    broker, venue = book
    trade = mirrored_long(broker, venue, quotes, advocate_reduced=True)
    risk = broker.positions["EUR_USD"].initial_risk
    when = h.NOW + timedelta(hours=9)
    venue.close(trade.id, price=1.0779, realized_pl=-17.75, reason="stop_loss", when=when)

    result = reconcile(broker, venue, "GBP")
    assert result.flags == [] and broker.positions == {}
    closed = result.closed[0]
    assert (closed.reason, closed.exit_price, closed.pnl, closed.closed_at) == ("stop_loss", 1.0779, -17.75, when)
    assert (closed.setup, closed.gate_path, closed.conviction, closed.advocate_reduced) == (
        Setup.PIN_BAR_REJECTION, GateOutcome.AGREE, 0.72, True)
    assert closed.initial_risk == pytest.approx(risk) and closed.r_multiple == pytest.approx(-17.75 / risk)
    assert (closed.oanda_trade_id, closed.proposal_id, closed.units) == ("101", "prop_1", 10_000)
    assert broker.balance == pytest.approx(100_000 - 17.75)  # OANDA's realised P&L, not a simulated one
    assert reconcile(broker, venue, "GBP").closed == []      # a second pass does not book it twice


def test_target_hit_and_manual_close(book, quotes):
    broker, venue = book
    trade = mirrored_long(broker, venue, quotes)
    venue.close(trade.id, 1.0850, 39.2, "take_profit")
    result = reconcile(broker, venue, "GBP")
    assert result.closed[0].reason == "take_profit" and result.closed[0].r_multiple > 2 and result.flags == []

    trade = mirrored_long(broker, venue, quotes)
    venue.close(trade.id, 1.0810, 7.2, "closed_on_oanda")
    result = reconcile(broker, venue, "GBP")
    assert result.closed[0].reason == "closed_on_oanda" and kinds(result) == ["closed_outside_desk"]


def test_closed_trade_older_than_the_recent_list_is_still_found(book, quotes):
    broker, venue = book
    trade = mirrored_long(broker, venue, quotes)
    venue.close(trade.id, 1.0779, -17.75)
    venue.closed_trades = lambda count=50: []  # it has scrolled out of the recent list
    assert reconcile(broker, venue, "GBP").closed[0].oanda_trade_id == trade.id


def test_levels_changed_on_oanda_win_and_are_flagged(book, quotes):
    broker, venue = book
    trade = mirrored_long(broker, venue, quotes)
    risk = broker.positions["EUR_USD"].initial_risk
    venue.trades[trade.id] = trade.model_copy(update={"stop_loss": 1.0801, "current_units": 6_000})
    result = reconcile(broker, venue, "GBP")
    pos = broker.positions["EUR_USD"]
    assert sorted(kinds(result)) == ["level_mismatch", "units_mismatch"]
    assert pos.stop_loss == 1.0801 and pos.take_profit == 1.0850
    assert pos.units == 10_000 and pos.initial_risk == risk  # R stays measured against the original trade


def test_trade_oanda_has_never_heard_of_is_flagged_and_kept(book, quotes):
    broker, venue = book
    trade = mirrored_long(broker, venue, quotes)
    del venue.trades[trade.id]
    result = reconcile(broker, venue, "GBP")
    assert kinds(result) == ["trade_missing"] and "EUR_USD" in broker.positions and result.closed == []


def test_untracked_oanda_trade_and_paper_only_position_are_flagged(book, quotes):
    broker, venue = book
    venue.add("USD_JPY", -5_000, 150.0)                                             # opened by hand on OANDA
    broker.execute(Order(instrument="GBP_USD", side=Side.SHORT, units=3_000), quotes)  # never reached OANDA
    result = reconcile(broker, venue, "GBP")
    assert sorted(kinds(result)) == ["paper_only", "untracked_oanda_trade"]
    assert "not placed by the desk" in str(result.flags[-1]) and set(broker.positions) == {"GBP_USD"}


def test_paper_fallback_that_did_reach_oanda_is_linked_by_proposal_id(book, quotes):
    broker, venue = book
    broker.execute(Order(instrument="EUR_USD", side=Side.LONG, units=10_000, stop_loss=1.0780, take_profit=1.0850,
                         proposal_id="prop_9"), quotes)
    venue.add("EUR_USD", 10_000, 1.0801, 1.0780, 1.0850, client_id="prop_9")  # the order went through after the timeout
    result = reconcile(broker, venue, "GBP")
    assert kinds(result) == ["linked_late"] and broker.positions["EUR_USD"].oanda_trade_id == "101"


def test_oanda_down_or_wrong_currency_leaves_the_book_alone(book, quotes):
    broker, venue = book
    mirrored_long(broker, venue, quotes)
    venue.down = True
    result = reconcile(broker, venue, "GBP")
    assert not result.ok and kinds(result) == ["reconcile_failed"] and "EUR_USD" in broker.positions
    venue.down = False
    result = reconcile(broker, venue, "USD")
    assert not result.ok and kinds(result) == ["account_currency_mismatch"]


def test_mirrored_positions_are_not_closed_by_the_paper_stop_check(book, quotes):
    broker, venue = book
    mirrored_long(broker, venue, quotes)
    broker.execute(Order(instrument="USD_JPY", side=Side.SHORT, units=1_000, stop_loss=151.0, take_profit=149.0), quotes)
    quotes["EUR_USD"] = Quote(instrument="EUR_USD", bid=1.0700, ask=1.0701)  # far through the stop
    quotes["USD_JPY"] = Quote(instrument="USD_JPY", bid=151.5, ask=151.52)
    broker.check_exits(quotes)
    assert set(broker.positions) == {"EUR_USD"}  # OANDA decides when the mirrored trade is closed
    assert [t.instrument for t in broker.closed_trades] == ["USD_JPY"]


# ---------------------------------------------------------------- full cycles with mirroring on


def macro(eur=("neutral", 0.3), gbp=("neutral", 0.3), jpy=("neutral", 0.3)):
    return h.submit(h.macro_views(EUR_USD=eur, GBP_USD=gbp, USD_JPY=jpy))


def one_trade_llm():
    """EUR_USD agreed long on a pin bar; the other two pairs neutral."""
    return FakeLLM([h.submit(h.BRIEF), macro(eur=("long", 0.8)),
                    h.submit(h.technical("long", MID["EUR_USD"], setup="pin_bar_rejection")), h.submit(h.critique("proceed", 0.05)),
                    h.submit(h.structure("long", MID["EUR_USD"])), h.submit(h.review("approve")),
                    h.submit(h.technical("neutral")), h.submit(h.technical("neutral"))])


def quiet_llm(n_technical=3):
    return FakeLLM([h.submit(h.BRIEF), macro()] + [h.submit(h.technical("neutral"))] * n_technical)


def test_order_is_mirrored_then_closed_by_oanda_and_recorded(tmp_path):
    venue, notifier = h.FakeOanda(Q), h.FakeNotifier()
    desk, log, _ = h.make_desk(one_trade_llm(), tmp_path, venue=venue, notifier=notifier)
    report = desk.run_cycle()
    eur = {p.instrument: p for p in report.pairs}["EUR_USD"]

    # one market order on OANDA with the stop and target attached, tagged with the proposal id
    assert venue.orders == [{"instrument": "EUR_USD", "units": eur.proposal.units, "stop_loss": eur.proposal.stop_loss,
                             "take_profit": eur.proposal.take_profit, "client_id": eur.proposal.id}]
    assert eur.status == TRADED and eur.fill.oanda_trade_id == "101" and "OANDA trade 101" in eur.detail
    assert eur.fill.price == Q["EUR_USD"].ask  # OANDA's fill price, no simulated slippage on top
    assert report.mirror and report.flags == []
    text = render(report)
    assert "MIRROR:" in text and "(OANDA practice trade 101)" in text and "| OANDA 101" in text
    log.close()

    book, _ = load_broker(EventLog(tmp_path / "desk.db"), "GBP", 100_000)
    pos = book.positions["EUR_USD"]
    assert (pos.oanda_trade_id, pos.setup, pos.gate_path) == ("101", Setup.PIN_BAR_REJECTION, GateOutcome.AGREE)

    # overnight OANDA hits the stop; the next cycle starts by reconciling
    tomorrow = h.NOW + timedelta(days=1)
    venue.close("101", price=pos.stop_loss, realized_pl=-310.0, reason="stop_loss", when=tomorrow - timedelta(hours=6))
    desk2, log2, _ = h.make_desk(quiet_llm(), tmp_path, feed=h.SampleFeed(tomorrow), now=tomorrow, venue=venue, notifier=notifier)
    report2 = desk2.run_cycle()
    assert [(t.instrument, t.reason, t.pnl) for t in report2.exits] == [("EUR_USD", "stop_loss", -310.0)]
    row = log2.closed_trades()[0]
    assert (row["setup"], row["gate_path"], row["oanda_trade_id"], row["reason"]) == (
        "pin_bar_rejection", "agree", "101", "stop_loss")
    assert row["conviction"] == pytest.approx(0.70)
    assert row["r_multiple"] == pytest.approx(-310.0 / pos.initial_risk) and row["initial_risk"] == pytest.approx(pos.initial_risk)
    assert report2.equity_start.balance == pytest.approx(100_000 - 310.0) and report2.equity_end.positions == []
    assert len(venue.orders) == 1 and report2.flags == []

    # alerts: new trade and cycle summary, then trade closed with its R multiple and another summary
    assert [m.split()[0] for m in notifier.sent] == ["NEW", "CYCLE", "TRADE", "CYCLE"]
    assert "pin_bar_rejection" in notifier.sent[0] and "OANDA practice trade 101" in notifier.sent[0]
    assert f"{row['r_multiple']:+.2f}R" in notifier.sent[2] and "-310.00 GBP" in notifier.sent[2]
    log2.close()


def test_oanda_unavailable_falls_back_to_paper_and_flags_it(tmp_path):
    venue = h.FakeOanda(Q)
    venue.orders_down = True
    desk, log, _ = h.make_desk(one_trade_llm(), tmp_path, venue=venue)
    report = desk.run_cycle()
    eur = {p.instrument: p for p in report.pairs}["EUR_USD"]
    assert eur.status == TRADED and eur.fill.oanda_trade_id is None and eur.detail.endswith("paper")
    assert eur.fill.price == pytest.approx(Q["EUR_USD"].ask + 0.2 * 0.0001)  # the paper broker's simulated fill
    assert len(report.flags) == 1 and report.flags[0].startswith("mirror_fallback [EUR_USD]")
    flag = log.recent_events(type="flag")[0]["payload"]
    assert (flag["kind"], flag["instrument"]) == ("mirror_fallback", "EUR_USD")
    assert "FLAGS (1)" in render(report) and "paper only" in render(report)
    log.close()

    # next cycle the paper only position is still managed by the paper stop check, and flagged
    venue.orders_down = False
    tomorrow = h.NOW + timedelta(days=1)
    desk2, log2, _ = h.make_desk(quiet_llm(2), tmp_path, feed=h.SampleFeed(tomorrow), now=tomorrow, venue=venue)
    report2 = desk2.run_cycle()
    assert any(f.startswith("paper_only [EUR_USD]") for f in report2.flags)
    log2.close()


def test_whole_account_unreachable_at_reconcile_means_paper_only_this_cycle(tmp_path):
    venue = h.FakeOanda(Q)
    venue.down = True
    desk, _, _ = h.make_desk(one_trade_llm(), tmp_path, venue=venue)
    report = desk.run_cycle()
    eur = {p.instrument: p for p in report.pairs}["EUR_USD"]
    assert eur.status == TRADED and eur.fill.oanda_trade_id is None and venue.orders == []
    assert [f.split(":")[0].split(" [")[0] for f in report.flags] == ["reconcile_failed", "mirror_fallback"]


def test_order_refused_by_oanda_is_not_booked(tmp_path):
    venue, notifier = h.FakeOanda(Q), h.FakeNotifier()
    venue.reject = "INSUFFICIENT_MARGIN"
    desk, log, _ = h.make_desk(one_trade_llm(), tmp_path, venue=venue, notifier=notifier)
    report = desk.run_cycle()
    eur = {p.instrument: p for p in report.pairs}["EUR_USD"]
    assert (eur.status, eur.stage) == (NOT_EXECUTED, "execution") and eur.fill is None
    assert report.equity_end.positions == [] and not log.recent_events(type="fill")
    assert "oanda_rejected [EUR_USD]" in report.flags[0] and "INSUFFICIENT_MARGIN" in report.flags[0]
    assert not any(m.startswith("NEW TRADE") for m in notifier.sent)


def test_mirroring_is_a_setting_and_dry_runs_never_touch_oanda(tmp_path):
    assert Settings().execution.mirror_to_oanda is False  # off unless settings.toml turns it on
    desk, _, _ = h.make_desk(one_trade_llm(), tmp_path)   # no venue: the paper broker alone, as before
    report = desk.run_cycle()
    assert not report.mirror and report.trades[0].fill.oanda_trade_id is None and "MIRROR" not in render(report)

    from agent_desk.orchestrator import Orchestrator
    venue, notifier = h.FakeOanda(Q), h.FakeNotifier()
    dry = Orchestrator(Settings(), FakeLLM([]), None, None, None, EventLog(":memory:"), dry_run=True,
                       venue=venue, notifier=notifier)
    assert dry.venue is None and dry.notifier is None


def test_kill_switch_and_errors_are_alerted_and_a_dead_notifier_never_breaks_the_cycle(tmp_path):
    # research fails → cycle error alert
    notifier = h.FakeNotifier()
    desk, log, _ = h.make_desk(FakeLLM([]), tmp_path, notifier=notifier)
    report = desk.run_cycle()
    assert notifier.sent[0].startswith("CYCLE ERROR at news_data") and notifier.sent[-1].startswith("CYCLE ")
    assert all(p.status != TRADED for p in report.pairs)
    log.close()

    # a broken notifier is logged as a flag event and the cycle still completes
    (tmp_path / "b").mkdir()
    desk, log, _ = h.make_desk(quiet_llm(), tmp_path / "b", notifier=h.FakeNotifier(works=False))
    assert desk.run_cycle().pairs[0].status == NO_TRADE
    assert log.recent_events(type="flag")[0]["payload"]["kind"] == "alert_failed"
    log.close()

    # the day's loss is past the limit → kill switch alert and note
    (tmp_path / "c").mkdir()
    notifier = h.FakeNotifier()
    desk, log, _ = h.make_desk(quiet_llm(), tmp_path / "c", notifier=notifier)
    from agent_desk.state import save_broker
    broker = PaperBroker("GBP", 100_000)
    broker.balance, broker.day_start_equity = 97_900.0, 100_000.0
    save_broker(log, broker, "2026-11-11")  # same trading day, so the baseline is not rolled
    report = desk.run_cycle()
    assert any(m.startswith("KILL SWITCH") for m in notifier.sent) and "Kill switch" in report.notes[0]
    assert log.recent_events(type="kill_switch")
    log.close()
