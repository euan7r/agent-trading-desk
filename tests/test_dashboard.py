"""Every dashboard page renders against a dry run database. Streamlit's headless test runner, no browser, no network."""

from pathlib import Path

import pytest

st = pytest.importorskip("streamlit")
from streamlit.testing.v1 import AppTest  # noqa: E402

from agent_desk.run import main  # noqa: E402
from agent_desk.storage import EventLog  # noqa: E402

APP = str(Path(__file__).resolve().parent.parent / "dashboard" / "app.py")
PAGES = ["Charts", "Trades and reasoning", "Performance", "Activity and flags", "Costs"]


@pytest.fixture
def dry_db(tmp_path, monkeypatch):
    """A settings file pointing at a fresh dry run database with one scripted cycle in it."""
    import requests

    def no_network(*a, **k):
        raise AssertionError("the dry run dashboard touched the network")

    monkeypatch.setattr(requests, "get", no_network)
    monkeypatch.setattr(requests.Session, "request", no_network)
    cfg = tmp_path / "settings.toml"
    cfg.write_text(f'[storage]\ndb_path = "{(tmp_path / "desk.db").as_posix()}"\n'
                   f'dry_run_db_path = "{(tmp_path / "dry.db").as_posix()}"\n')
    assert main(["--once", "--dry-run", "--settings", str(cfg)]) == 0
    monkeypatch.setenv("DESK_DASHBOARD_DRY_RUN", "1")
    monkeypatch.setenv("DESK_DASHBOARD_SETTINGS", str(cfg))
    st.cache_resource.clear()
    yield tmp_path
    st.cache_resource.clear()


def text_of(at) -> str:
    parts = []
    for kind in ("header", "subheader", "caption", "markdown", "info", "warning", "error", "metric"):
        for el in getattr(at, kind):
            parts.append(str(getattr(el, "value", "")) + " " + str(getattr(el, "label", "")))
    return "\n".join(parts)


def open_page(name: str):
    at = AppTest.from_file(APP, default_timeout=60)
    at.query_params["page"] = name.split()[0].lower()
    at.run()
    assert not at.exception, [str(e.value) for e in at.exception]
    assert at.sidebar.radio[0].value == name
    return at


@pytest.mark.parametrize("page", PAGES)
def test_every_page_renders_on_dry_run_data(dry_db, page):
    at = open_page(page)
    assert at.header[0].value == page
    assert not at.error, [e.value for e in at.error]
    assert any("DRY RUN" in w.value for w in at.sidebar.warning)
    assert any("cannot place, edit or close orders" in c.value for c in at.sidebar.caption)
    assert not (dry_db / "desk.db").exists()  # the real book is never created by looking at a dry run


def test_charts_page_has_selectors_and_the_open_trade(dry_db):
    at = open_page("Charts")
    pair, tf, price = at.selectbox
    assert pair.options == ["EUR_USD", "GBP_USD", "USD_JPY"] and tf.options == ["M15", "H1", "H4", "D"] and tf.value == "H4"
    assert price.options == ["Bid", "Mid", "Ask"] and price.value == "B"  # bid by default, like TradingView
    assert "never sample data" in text_of(at)
    table = at.dataframe[0].value
    assert list(table["Setup"]) == ["trend_continuation"] and list(table["Side"]) == ["long"]
    tf.set_value("M15")
    price.set_value("M")
    pair.set_value("USD_JPY")
    at.run()
    assert not at.exception and "No open trade on USD_JPY" in text_of(at)


def test_trades_page_shows_the_reasoning_chain(dry_db):
    at = open_page("Trades and reasoning")
    body = text_of(at)
    assert "Open trades (2)" in body and "Closed trades (0)" in body and "Reasoning chain: EUR_USD long" in body
    labels = [e.label for e in at.expander]
    assert labels == ["1. News and data brief", "2. Macro view", "3. Technical view and setup", "4. Consensus gate",
                      "5. Devil's advocate", "6. Risk engine checks (hard limits, plain code)", "7. Risk officer",
                      "8. Size, levels and result"]
    metrics = {m.label: m.value for m in at.metric}
    assert metrics["Setup"] == "trend continuation" and metrics["Gate path"] == "agree" and metrics["R multiple"] == "open"
    checks = at.dataframe[-1].value
    assert "max_stop_atr" in list(checks["Check"]) and set(checks["Result"]) == {"pass"}


def test_performance_page_explains_thin_history_and_leaves_out_missing_benchmarks(dry_db):
    at = open_page("Performance")
    body = text_of(at)
    assert "day(s) of equity history" in body and "No closed trades yet" in body
    assert "No market data for:" in body and "SPX500_USD D mid" in body and "SAMPLE" not in body
    assert list(at.dataframe[0].value[""]) == ["Desk"]  # no benchmark line is invented offline


def test_performance_page_with_closed_trades_shows_breakdowns(dry_db):
    from datetime import datetime, timedelta, timezone
    from agent_desk.schemas import ClosedTrade, GateOutcome, Setup, Side

    t0 = datetime(2026, 11, 2, 13, tzinfo=timezone.utc)
    log = EventLog(dry_db / "dry.db")
    for i, (setup, pnl, r) in enumerate([(Setup.FAKEOUT, 300.0, 2.0), (Setup.FAKEOUT, -150.0, -1.0), (Setup.MACRO_ONLY, 80.0, 0.6)]):
        log.record_closed_trade(ClosedTrade(
            instrument="EUR_USD", side=Side.LONG, units=1000, entry_price=1.08, exit_price=1.09, pnl=pnl, reason="take_profit",
            opened_at=t0, closed_at=t0 + timedelta(hours=10 + i), setup=setup, initial_risk=150.0, r_multiple=r,
            gate_path=GateOutcome.AGREE, proposal_id=f"prop_{i}",
        ))
    log.close()
    at = open_page("Performance")
    assert "Closed trades: breakdowns (3)" in text_of(at) and [t.label for t in at.tabs] == ["By setup", "By gate path", "By pair"]
    by_setup = at.dataframe[1].value
    assert list(by_setup[""]) == ["fakeout", "macro_only"] and list(by_setup["Trades"]) == [2, 1]

    at = open_page("Trades and reasoning")  # closed trades with no trail in the log are handled
    assert "Closed trades (3)" in text_of(at) and not at.exception


def test_activity_and_costs_pages(dry_db):
    at = open_page("Activity and flags")
    body = text_of(at)
    for heading in ("Latest cycles", "Reconciliation flags", "Errors", "Conflicts (macro against technical)", "Filtered setups"):
        assert heading in body
    cycles = at.dataframe[0].value
    assert list(cycles["Mode"]) == ["dry-run"] and list(cycles["Traded"]) == [2]
    assert "USD_JPY" in at.dataframe[1].value["Pair"].tolist()  # the scripted conflict

    at = open_page("Costs")
    metrics = {m.label: m.value for m in at.metric}
    assert metrics["Cycles"] == "1" and metrics["Estimated spend"] == "$0.0000"
    assert "technical_agent" in at.dataframe[0].value["Agent"].tolist()


def test_dashboard_without_keys_says_how_to_start_it(tmp_path, monkeypatch):
    for key in ("OANDA_API_TOKEN", "OANDA_ACCOUNT_ID"):
        monkeypatch.setenv(key, "")
    cfg = tmp_path / "settings.toml"
    cfg.write_text(f'[storage]\ndb_path = "{(tmp_path / "desk.db").as_posix()}"\n')
    monkeypatch.setenv("DESK_DASHBOARD_DRY_RUN", "0")
    monkeypatch.setenv("DESK_DASHBOARD_SETTINGS", str(cfg))
    st.cache_resource.clear()
    at = AppTest.from_file(APP, default_timeout=60).run()
    assert "--dry-run" in at.error[0].value and not at.exception
    st.cache_resource.clear()
