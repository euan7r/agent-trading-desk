"""The dashboard's calculations: performance maths, trade chains, activity, costs, chart data. No network."""

import inspect
import json
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta, timezone

import pytest

from agent_desk.analysis import activity, chart_server, chartdata, sources, trades as trade_data
from agent_desk.analysis import performance as perf
from agent_desk.config import Settings
from agent_desk.data import sample
from agent_desk.data.cache import DataCache
from agent_desk.llm.fake import FakeLLM
from agent_desk.oanda_trading import OandaTradeReader, OandaTrader
from agent_desk.schemas import Candle
from agent_desk.storage import EventLog
from tests import helpers as h

D0 = date(2026, 1, 5)
PAIRS = ["EUR_USD", "GBP_USD", "USD_JPY"]
Q = sample.quotes(PAIRS + ["GBP_JPY"], h.NOW)
MID = {p: q.mid for p, q in Q.items()}


def series(values, start=D0):
    return [(start + timedelta(days=i), v) for i, v in enumerate(values)]


def daily(closes, start=D0, rng=0.004):
    t0 = datetime(start.year, start.month, start.day, tzinfo=timezone.utc)
    out, prev = [], closes[0]
    for i, c in enumerate(closes):
        out.append(Candle(time=t0 + timedelta(days=i), open=prev, high=max(prev, c) + rng, low=min(prev, c) - rng, close=c))
        prev = c
    return out


# ---------------------------------------------------------------- performance maths


def test_daily_equity_keeps_the_last_snapshot_of_each_day():
    rows = [{"ts": "2026-01-05T13:00:00+00:00", "equity": 100.0}, {"ts": "2026-01-05T13:05:00+00:00", "equity": 101.0},
            {"ts": "2026-01-06T13:00:00+00:00", "equity": 99.0}]
    assert perf.daily_equity(rows) == [(D0, 101.0), (D0 + timedelta(days=1), 99.0)]
    assert perf.daily_equity([]) == []


def test_returns_drawdown_and_total_return():
    s = series([100, 110, 99, 104.5])
    assert perf.returns(s) == pytest.approx([0.10, -0.10, 5.5 / 99])
    assert perf.max_drawdown(s) == pytest.approx(-0.10)
    assert perf.total_return(s) == pytest.approx(0.045)
    assert perf.max_drawdown(series([100, 101, 102])) == 0.0
    assert perf.max_drawdown(series([100])) is None and perf.total_return(series([100])) is None


def test_volatility_and_sharpe():
    s = series([100, 101, 100, 101, 100])
    rets = perf.returns(s)
    mean = sum(rets) / 4
    sd = (sum((r - mean) ** 2 for r in rets) / 3) ** 0.5
    assert perf.volatility(s) == pytest.approx(sd * 252 ** 0.5)
    assert perf.sharpe(s) == pytest.approx(mean / sd * 252 ** 0.5)
    # over a cash series that earned something, the Sharpe ratio is lower
    cash = series([100, 100.01, 100.02, 100.03, 100.04])
    assert perf.sharpe(s, cash) < perf.sharpe(s)
    assert perf.sharpe(series([100, 101])) is None             # one return: no standard deviation
    assert perf.sharpe(series([100, 100, 100, 100])) is None   # no variation
    assert perf.volatility(series([100])) is None


def test_correlation_uses_common_days_only():
    a = series([100, 102, 101, 105, 104])
    assert perf.correlation(a, [(d, v * 3) for d, v in a]) == pytest.approx(1.0)
    mirror = perf.rebase([(d, 1 / v) for d, v in a], 100)
    assert perf.correlation(a, mirror) < -0.99
    assert perf.correlation(a, series([1, 2, 3], start=D0 + timedelta(days=30))) is None  # no overlap
    assert perf.correlation(a[:3], a[:3]) is None                                        # too few returns


def test_rebase_and_clip():
    s = series([50, 55, 60])
    assert perf.rebase(s, 1000) == series([1000, 1100, 1200])
    assert perf.rebase([], 1000) == []
    assert perf.clip(s, D0 + timedelta(days=1)) == s[1:]


def test_cash_compounds_daily_at_the_latest_published_rate():
    days = [D0, D0 + timedelta(days=1), D0 + timedelta(days=4)]  # a weekend: three days of interest in one step
    rates = [(D0 - timedelta(days=2), 3.65), (D0 + timedelta(days=1), 7.30)]
    cash = perf.cash_at_rate(rates, days, 100_000)
    assert cash[0] == (D0, 100_000)
    assert cash[1][1] == pytest.approx(100_000 * (1 + 0.0365 / 365))
    assert cash[2][1] == pytest.approx(cash[1][1] * (1 + 0.0730 / 365) ** 3)
    assert perf.cash_at_rate([], days, 100)[-1][1] == 100  # no rate known: cash earns nothing
    assert perf.cash_at_rate(rates, [], 100) == []


def test_vol_matched_line_has_the_target_volatility():
    bench = series([100, 104, 99, 103, 98, 105])
    target = perf.volatility(bench) / 4
    matched = perf.vol_matched(bench, target)
    assert perf.volatility(matched) == pytest.approx(target)
    assert matched[0] == bench[0] and len(matched) == len(bench)
    assert perf.vol_matched(bench, None) == [] and perf.vol_matched(series([100, 100, 100]), 0.1) == []


def test_trend_baseline_goes_with_the_trend_and_risks_the_desk_amount():
    up = daily([1.0 + 0.002 * i for i in range(120)])
    start = up[60].time.date()
    out = perf.trend_baseline({"EUR_USD": up}, lambda pair, day: 1.0, 100_000, 0.5, start)
    assert out[0] == (start, 100_000) and out[-1][1] > 100_000 and len(out) == 60
    # sized so 1.5 x ATR against it loses 0.5% of equity: ATR here is 0.008 + 0.002 = 0.010 per day
    units = (out[1][1] - out[0][1]) / 0.002
    assert units == pytest.approx(100_000 * 0.005 / (1.5 * 0.010), rel=0.01)

    down = daily([2.0 - 0.002 * i for i in range(120)])
    assert perf.trend_baseline({"EUR_USD": down}, lambda p, d: 1.0, 100_000, 0.5, start)[-1][1] > 100_000  # short
    flat = perf.trend_baseline({"EUR_USD": up}, lambda p, d: 0.0, 100_000, 0.5, start)                    # no conversion rate
    assert {v for _, v in flat} == {100_000}
    assert perf.trend_baseline({"EUR_USD": up[:30]}, lambda p, d: 1.0, 100_000, 0.5, D0) [-1][1] == 100_000  # no signal yet


def test_trend_baseline_converts_into_the_account_currency():
    up = daily([1.0 + 0.002 * i for i in range(120)])
    start = up[60].time.date()
    base = perf.trend_baseline({"EUR_USD": up}, lambda p, d: 1.0, 100_000, 0.5, start)
    half = perf.trend_baseline({"EUR_USD": up}, lambda p, d: 0.5, 100_000, 0.5, start)
    # a cheaper quote currency means more units for the same risk, so the account currency P&L is the same
    assert half[-1][1] == pytest.approx(base[-1][1])


def test_group_stats_and_r_distribution():
    t0 = "2026-11-02T13:00:00+00:00"
    rows = [
        {"setup": "fakeout", "gate_path": "agree", "instrument": "EUR_USD", "pnl": 200.0, "r_multiple": 2.1, "opened_at": t0, "closed_at": t0},
        {"setup": "fakeout", "gate_path": "agree", "instrument": "GBP_USD", "pnl": -100.0, "r_multiple": -1.0, "opened_at": t0, "closed_at": t0},
        {"setup": "macro_only", "gate_path": "macro_only", "instrument": "EUR_USD", "pnl": -50.0, "r_multiple": -0.4, "opened_at": t0, "closed_at": t0},
        {"setup": "macro_only", "gate_path": None, "instrument": "EUR_USD", "pnl": 10.0, "r_multiple": None, "opened_at": t0, "closed_at": t0},
    ]
    by_setup = {s.setup: s for s in perf.group_stats(rows, "setup")}
    assert (by_setup["fakeout"].trades, by_setup["fakeout"].win_rate, by_setup["fakeout"].total_pnl) == (2, 0.5, 100.0)
    assert {s.setup: s.trades for s in perf.group_stats(rows, "gate_path")} == {"agree": 2, "macro_only": 1, "unknown": 1}
    assert {s.setup: s.trades for s in perf.group_stats(rows, "instrument")} == {"EUR_USD": 3, "GBP_USD": 1}
    assert perf.r_distribution(rows) == [
        ("-1.0 to -0.5R", 1), ("-0.5 to +0.0R", 1), ("+0.0 to +0.5R", 0), ("+0.5 to +1.0R", 0),
        ("+1.0 to +1.5R", 0), ("+1.5 to +2.0R", 0), ("+2.0 to +2.5R", 1),
    ]
    assert sum(n for _, n in perf.r_distribution(rows)) == 3 and perf.r_distribution([]) == []


def test_summary_row():
    s = series([100, 102, 101, 105, 104])
    row = perf.summary_row("Desk", s, None, [(d, v * 2) for d, v in s])
    assert row["name"] == "Desk" and row["days"] == 5 and row["corr_to_market"] == pytest.approx(1.0)
    assert perf.summary_row("x", series([100]))["sharpe"] is None


# ---------------------------------------------------------------- a real log to read: one mirrored trade, then stopped


def macro(eur=("neutral", 0.3), gbp=("neutral", 0.3), jpy=("neutral", 0.3)):
    return h.submit(h.macro_views(EUR_USD=eur, GBP_USD=gbp, USD_JPY=jpy))


@pytest.fixture
def desk_log(tmp_path):
    """Cycle 1: EUR_USD pin bar long (size cut twice), GBP_USD named fakeout but neutral, USD_JPY conflict.
    Cycle 2, next day: OANDA has stopped the EUR_USD trade out."""
    venue = h.FakeOanda(Q)
    llm = FakeLLM([h.submit(h.BRIEF), macro(eur=("long", 0.8), jpy=("long", 0.7)),
                   h.submit(h.technical("long", MID["EUR_USD"], setup="pin_bar_rejection")), h.submit(h.critique("reduce", 0.05)),
                   h.submit(h.structure("long", MID["EUR_USD"])), h.submit(h.review("reduce", 0.5)),
                   h.submit({**h.technical("neutral"), "setup": "fakeout"}),
                   h.submit(h.technical("short", MID["USD_JPY"], atr=1.0, setup="trend_continuation"))])
    desk, log, _ = h.make_desk(llm, tmp_path, venue=venue)
    first = desk.run_cycle()
    eur = {p.instrument: p for p in first.pairs}["EUR_USD"]
    log.close()

    tomorrow = h.NOW + timedelta(days=1)
    venue.close("101", price=eur.proposal.stop_loss, realized_pl=-150.0, reason="stop_loss", when=tomorrow - timedelta(hours=5))
    venue.add("GBP_USD", -2_000, 1.25, 1.26, 1.23)  # a trade opened by hand on OANDA
    llm2 = FakeLLM([h.submit(h.BRIEF), macro()] + [h.submit(h.technical("neutral"))] * 3)
    desk2, log2, _ = h.make_desk(llm2, tmp_path, feed=h.SampleFeed(tomorrow), now=tomorrow, venue=venue)
    desk2.run_cycle()
    return log2, eur, venue


# ---------------------------------------------------------------- trades and the reasoning chain


def test_chain_holds_every_step_from_brief_to_r_multiple(desk_log):
    log, eur, _ = desk_log
    closed = trade_data.closed_trades(log)
    assert len(closed) == 1 and closed[0]["proposal_id"] == eur.proposal.id
    chain = trade_data.trade_chain(log, closed[0]["proposal_id"])

    assert chain["instrument"] == "EUR_USD" and chain["status"] == "traded" and chain["setup"] == "pin_bar_rejection"
    assert chain["brief"]["summary"] == h.BRIEF["summary"]
    assert chain["macro"]["bias"] == "long" and "Rate differentials" in chain["macro"]["thesis"]
    assert chain["technical"]["setup"] == "pin_bar_rejection" and chain["technical"]["reasoning"]
    assert chain["gate"]["outcome"] == "agree"
    assert chain["critique"]["verdict"] == "reduce" and chain["conviction"] == pytest.approx(0.70)
    checks = {c["name"]: c["passed"] for c in chain["engine_checks"]}
    assert chain["engine_approved"] is True and checks["max_stop_atr"] and checks["daily_loss_limit"] and len(checks) == 12
    assert chain["review"]["decision"] == "reduce"
    assert chain["size"]["advocate_reduced"] and chain["size"]["officer_reduced"]
    assert chain["size"]["units_final"] == eur.fill.units < chain["size"]["units_proposed"]
    assert chain["fill"]["oanda_trade_id"] == "101" and chain["levels_source"] == "structurer"
    assert chain["closed"][0]["reason"] == "stop_loss" and chain["closed"][0]["r_multiple"] < 0


def test_chain_is_none_when_the_log_has_no_trail(desk_log):
    log, _, _ = desk_log
    assert trade_data.trade_chain(log, "prop_missing") is None and trade_data.trade_chain(log, None) is None


def test_open_trades_from_the_book_with_oanda_as_the_source_of_truth(tmp_path):
    venue = h.FakeOanda(Q)
    llm = FakeLLM([h.submit(h.BRIEF), macro(eur=("long", 0.8)), h.submit(h.technical("neutral")),
                   h.submit(h.critique("proceed", 0.0)), h.submit(h.review("approve")),
                   h.submit(h.technical("neutral")), h.submit(h.technical("neutral"))])
    desk, log, _ = h.make_desk(llm, tmp_path, venue=venue)
    desk.run_cycle()

    book_only = trade_data.open_trades(log)
    assert [(t["instrument"], t["setup"], t["source"], t["oanda_trade_id"]) for t in book_only] == [
        ("EUR_USD", "macro_only", "book", "101")]

    venue.trades["101"] = venue.trades["101"].model_copy(update={"stop_loss": 1.0})  # the stop was moved on OANDA
    manual = venue.add("USD_JPY", -3_000, 150.0, 151.0, 148.0)
    rows = trade_data.open_trades(log, venue.open_trades())
    eur, jpy = rows
    assert (eur["stop"], eur["source"], eur["setup"]) == (1.0, "OANDA", "macro_only")
    assert (jpy["instrument"], jpy["side"], jpy["units"], jpy["source"]) == ("USD_JPY", "short", 3_000, "OANDA (not in the book)")
    assert jpy["oanda_trade_id"] == manual.id


def test_dry_run_database_uses_the_latest_cycle_for_open_trades(tmp_path):
    from agent_desk.llm.demo import DemoLLM
    from agent_desk.orchestrator import Orchestrator
    from agent_desk.data.calendar import CalendarService
    from agent_desk.data.market import CachedFeed
    from agent_desk.data.news import NewsService

    s, log = Settings(), EventLog(tmp_path / "dry.db")
    cache = DataCache(log, offline=True)
    Orchestrator(s, DemoLLM(), CachedFeed(None, cache), CalendarService(h.SampleCalendar(), cache, s.data.currencies),
                 NewsService({}, cache), log, dry_run=True).run_cycle()
    assert log.get_state("paper_broker") is None  # dry runs never save the book
    positions, source = trade_data.book_positions(log)
    assert source == "latest cycle" and {p["instrument"] for p in positions} == {"EUR_USD", "GBP_USD"}
    rows = trade_data.open_trades(log)
    assert {t["setup"] for t in rows} == {"trend_continuation", "macro_only"}
    assert trade_data.trade_chain(log, rows[0]["proposal_id"])["gate"]["outcome"] in {"agree", "macro_only"}
    assert trade_data.book_positions(EventLog(":memory:")) == ([], "none")


# ---------------------------------------------------------------- activity, flags, costs


def test_activity_rows(desk_log):
    log, _, _ = desk_log
    latest, first = activity.cycles(log)
    assert (first["traded"], first["exits"], first["mirror"], first["mode"]) == (1, 0, True, "live")
    assert (latest["traded"], latest["exits"], latest["flags"]) == (0, 1, 1)
    assert "EUR_USD traded@execution" in first["outcomes"] and "USD_JPY no_trade@gate" in first["outcomes"]

    assert [(c["instrument"], "vs" in c["reason"]) for c in activity.conflicts(log)] == [("USD_JPY", True)]

    filtered = {f["instrument"]: f for f in activity.filtered_setups(log)}
    assert set(filtered) == {"GBP_USD", "USD_JPY"}  # the traded pin bar is not listed
    assert filtered["GBP_USD"]["filtered_at"].startswith("playbook rule") and filtered["GBP_USD"]["setup"] == "fakeout"
    assert filtered["USD_JPY"]["filtered_at"] == "gate" and filtered["USD_JPY"]["reasoning"]

    flag = activity.flags(log)[0]
    assert (flag["kind"], flag["instrument"]) == ("untracked_oanda_trade", "GBP_USD")
    assert activity.errors(log) == []


def test_errors_are_listed(tmp_path):
    desk, log, _ = h.make_desk(FakeLLM([]), tmp_path)  # research fails straight away
    desk.run_cycle()
    err = activity.errors(log)[0]
    assert err["kind"] == "agent_error" and "news_data" in err["where"] and "FakeLLM ran out" in err["detail"]
    assert activity.cycles(log)[0]["traded"] == 0 and "Research failed" in activity.cycles(log)[0]["notes"]


def test_costs_per_agent_and_per_cycle(desk_log):
    log, _, _ = desk_log
    prices = {"sonnet": (2.0, 10.0)}
    agents = {a["agent"]: a for a in activity.cost_by_agent(log, prices)}
    # two cycles: 2 briefs, 2 macro calls, 6 technical views, 1 critique, 1 structure, 1 review
    assert {k: v["calls"] for k, v in agents.items()} == {
        "news_data_analyst": 2, "macro_analyst": 2, "technical_agent": 6, "devils_advocate": 1, "structurer": 1, "risk_officer": 1}
    tech = agents["technical_agent"]
    assert tech["tokens"] == 6 * 1200 and tech["cost_usd"] == pytest.approx(6 * (1000 * 2 + 200 * 10) / 1e6)

    latest, first = activity.cost_by_cycle(log, prices)
    assert (first["calls"], first["tokens"], latest["calls"]) == (8, 8 * 1200, 5)
    assert first["cost_usd"] == pytest.approx(8 * 0.004)
    totals = activity.cost_totals([latest, first])
    assert totals["cycles"] == 2 and totals["cost_usd"] == pytest.approx(13 * 0.004)
    assert totals["avg_cost_usd"] == pytest.approx(totals["cost_usd"] / 2)
    assert sum(a["cost_usd"] for a in agents.values()) == pytest.approx(totals["cost_usd"])
    assert activity.cost_totals([]) == {"cycles": 0, "tokens": 0, "cost_usd": 0.0, "avg_cost_usd": 0.0}


def test_events_can_be_filtered(desk_log):
    log, eur, _ = desk_log
    assert len(log.events(type="cycle_report")) == 2
    run_id = log.events(type="pair_outcome", contains=eur.proposal.id)[0]["run_id"]
    assert {e["type"] for e in log.events(run_id=run_id, limit=500)} >= {"gate", "order", "fill", "risk_verdict"}
    ids = [e["id"] for e in log.events(type="gate", newest_first=False)]
    assert ids == sorted(ids) and len(log.events(type="gate", limit=2)) == 2


# ---------------------------------------------------------------- chart payload


def h4(n=260, start=datetime(2026, 10, 1, tzinfo=timezone.utc)):
    out, price = [], 1.08
    for i in range(n):
        nxt = price + (0.001 if (i // 7) % 2 == 0 else -0.0008)
        out.append(Candle(time=start + timedelta(hours=4 * i), open=price, high=max(price, nxt) + 0.0004,
                          low=min(price, nxt) - 0.0004, close=nxt))
        price = nxt
    return out


def test_chart_payload_has_candles_overlays_trade_lines_and_markers():
    candles = h4()
    candles.append(Candle(time=candles[-1].time + timedelta(hours=4), open=1.09, high=1.0902, low=1.07, close=1.0899))  # bullish pin
    candles.append(candles[-1].model_copy(update={"time": candles[-1].time + timedelta(hours=4), "complete": False}))
    days = daily([1.07, 1.08, 1.09])
    opened, closed_at = candles[100].time + timedelta(hours=1), candles[140].time + timedelta(minutes=5)
    open_trades = [
        {"instrument": "EUR_USD", "side": "long", "units": 46_000, "entry": 1.071811, "stop": 1.06371, "target": 1.08914,
         "setup": "pin_bar_rejection", "opened_at": candles[250].time.isoformat(), "source": "OANDA", "oanda_trade_id": "101"},
        {"instrument": "GBP_USD", "side": "short", "units": 1, "entry": 1.25, "stop": 1.26, "target": 1.23, "setup": "fakeout",
         "opened_at": candles[250].time.isoformat()},
    ]
    closed = [{"instrument": "EUR_USD", "side": "short", "setup": "fakeout", "opened_at": opened.isoformat(),
               "closed_at": closed_at.isoformat(), "r_multiple": 2.04},
              {"instrument": "EUR_USD", "side": "long", "setup": "macro_only", "r_multiple": None,
               "opened_at": (candles[0].time - timedelta(days=30)).isoformat(), "closed_at": (candles[0].time - timedelta(days=29)).isoformat()}]
    p = chartdata.chart_payload("EUR_USD", "H4", candles, days, open_trades, closed, sample=True)

    assert json.loads(json.dumps(p)) == p  # plain JSON
    assert (p["instrument"], p["timeframe"], p["digits"], p["sample"]) == ("EUR_USD", "H4", 5, True)
    assert len(p["candles"]) == 262 and p["candles"][0]["time"] == chartdata.ts(candles[0].time)
    assert [c["time"] for c in p["candles"]] == sorted(c["time"] for c in p["candles"])

    # EMAs use completed candles only and line up with the candle they belong to
    assert {k: len(v) for k, v in p["ema"].items()} == {"20": 261 - 19, "50": 261 - 49, "200": 261 - 199}
    assert p["ema"]["20"][0]["time"] == chartdata.ts(candles[19].time) and p["ema"]["200"][-1]["time"] == chartdata.ts(candles[260].time)
    assert p["prev_day"] == {"high": 1.094, "low": 1.076}
    assert 1 <= len(p["swings"]["highs"]) <= 3 and 1 <= len(p["swings"]["lows"]) <= 3 and p["swings"]["highs"][-1]["label"] in {"HH", "LH"}
    assert p["pins"][-1] == {"time": chartdata.ts(candles[260].time), "direction": "bullish"}

    # only this pair's open trade, with its lines and its setup colour
    assert p["trades"] == [{"side": "long", "units": 46_000, "setup": "pin_bar_rejection", "color": "#e6a700",
                            "entry": 1.07181, "stop": 1.06371, "target": 1.08914, "source": "OANDA", "oanda_trade_id": "101"}]
    # markers: closed trade entry and exit snapped to their candles, open trade entry; the trade before the chart is skipped
    assert [(m["time"], m["shape"], m["color"], m["text"]) for m in p["markers"]] == [
        (chartdata.ts(candles[100].time), "arrowDown", "#a855f7", "short fakeout"),
        (chartdata.ts(candles[140].time), "circle", "#a855f7", "exit +2.0R"),
        (chartdata.ts(candles[250].time), "arrowUp", "#e6a700", "long pin_bar_rejection"),
    ]
    assert set(chartdata.SETUP_COLORS) == {"pin_bar_rejection", "fakeout", "trend_continuation", "macro_only", "none"}


def test_chart_payload_survives_thin_data_and_jpy_precision():
    p = chartdata.chart_payload("USD_JPY", "D", daily([150.0, 151.0, 150.5]), [], [], [])
    assert p["digits"] == 3 and p["prev_day"] is None and p["ema"]["20"] == [] and p["markers"] == []
    assert chartdata.chart_payload("EUR_USD", "H1", [], [], [], [])["candles"] == []
    assert chartdata.setup_color("something new") == chartdata.SETUP_COLORS["none"]
    assert chartdata.ts("2026-01-05T00:00:00") == chartdata.ts(datetime(2026, 1, 5, tzinfo=timezone.utc))


# ---------------------------------------------------------------- data sources: cache, offline, read only


class CountingFeed:
    def __init__(self):
        self.calls = []

    def get_candles(self, instrument, granularity="H1", count=100):
        self.calls.append((instrument, granularity, count))
        if instrument == "BROKEN":
            raise ConnectionError("down")
        return sample.candles(instrument, granularity, count, h.NOW)


def test_parse_sonia():
    raw = b"DATE,IUDSOIA\r\n09 Nov 2026,3.9842\r\n10 Nov 2026,3.9837\r\n11 Nov 2026,\r\nnot a row\r\n"
    assert sources.parse_sonia(raw) == [(date(2026, 11, 9), 3.9842), (date(2026, 11, 10), 3.9837)]
    assert sources.parse_sonia("") == []


def test_live_fetches_are_cached_with_a_time_to_live(tmp_path):
    clock = [h.NOW]
    log = EventLog(tmp_path / "desk.db")
    feed, urls = CountingFeed(), []

    def fetch_url(url):
        urls.append(url)
        return b"DATE,IUDSOIA\r\n02 Nov 2026,3.98\r\n"

    data = sources.DashboardData(Settings(), log, DataCache(log, now=lambda: clock[0]), feed=feed, fetch_url=fetch_url)
    assert len(data.candles("EUR_USD", "H1", 300)) == 300
    data.candles("EUR_USD", "H1", 300)
    assert len(feed.calls) == 1                         # second call inside the 4 seconds is served from the cache
    clock[0] += timedelta(seconds=5)
    data.candles("EUR_USD", "H1", 300)
    assert len(feed.calls) == 2

    assert data.sonia(date(2026, 11, 10)) == [(date(2026, 11, 2), 3.98)]
    data.sonia(date(2026, 11, 12))
    assert len(urls) == 1 and "IUDSOIA" in urls[0] and "Datefrom=01/Nov/2026" in urls[0]

    assert data.candles("BROKEN", "H1", 10) == [] and "OANDA candles" in data.problems  # a failure is shown, not raised
    assert data.oanda_open_trades() is None                                              # no reader: nothing to ask
    assert not data.sample_used


def test_offline_replays_the_cache_and_falls_back_to_labelled_sample_data(tmp_path):
    log = EventLog(tmp_path / "dry.db")
    cached = [c.model_dump(mode="json") for c in sample.candles("EUR_USD", "D", 250, h.NOW)][:7]
    log.cache_put("candles:EUR_USD:D:250", cached)  # what a real cycle left behind
    data = sources.DashboardData(Settings(), log, DataCache(log, offline=True), dry_run=True,
                                 fetch_url=lambda url: pytest.fail("offline mode touched the network"))
    assert len(data.candles("EUR_USD", "D", 250)) == 7 and not data.sample_used
    assert len(data.candles("EUR_USD", "M15", 300)) == 300 and data.sample_used == {"EUR_USD M15"}
    assert data.sonia(date(2026, 11, 10))[0][1] == sample.SONIA_PCT and "SONIA" in data.sample_used

    chart = data.chart("EUR_USD", "M15")
    assert chart["sample"] is True and len(chart["candles"]) == 300
    with pytest.raises(ValueError):
        data.chart("AUD_USD", "H4")
    with pytest.raises(ValueError):
        data.chart("EUR_USD", "W")


def test_performance_bundle_offline(tmp_path):
    log = EventLog(tmp_path / "dry.db")
    for i, eq in enumerate([100_000, 100_400, 100_100, 100_900, 101_200]):
        log._exec("INSERT INTO equity (ts, balance, unrealised, equity) VALUES (?, ?, 0, ?)",
                  ((h.NOW - timedelta(days=4 - i)).isoformat(), eq, eq))
    data = sources.DashboardData(Settings(), log, DataCache(log, offline=True), dry_run=True)
    result = data.performance(60, today=h.NOW.date())
    s = result["series"]
    assert result["start"] == h.NOW.date() - timedelta(days=60) and result["start_equity"] == 100_000
    assert len(s["Desk"]) == 5 and s["S&P 500"][0][1] == pytest.approx(100_000)
    assert s["Cash at SONIA"][0][1] == 100_000 and s["Cash at SONIA"][-1][1] > 100_000
    assert len(s["Trend following baseline"]) > 30 and s["Trend following baseline"][0][1] == 100_000
    matched = s["S&P 500 at the desk's volatility"]
    assert perf.volatility(matched) == pytest.approx(perf.volatility(s["Desk"]))
    rows = {r["name"]: r for r in result["summary"]}
    assert rows["Desk"]["sharpe"] is not None and rows["Desk"]["max_drawdown"] == pytest.approx(100_100 / 100_400 - 1)
    assert rows["S&P 500"]["corr_to_market"] is None and "SPX500_USD D" in result["sample"]

    empty = sources.DashboardData(Settings(), EventLog(":memory:"), DataCache(EventLog(":memory:"), offline=True), dry_run=True)
    assert empty.performance(30, today=h.NOW.date())["series"]["Desk"] == []


def test_sample_intraday_bars_tile_their_four_hour_candle():
    h4_bars = sample.candles("EUR_USD", "H4", 2, h.NOW)
    for tf, n in (("H1", 4), ("M15", 16)):
        bars = sample.candles("EUR_USD", tf, 2 * n, h.NOW)
        assert len(bars) == 2 * n
        last = bars[-n:]
        assert (last[0].open, last[-1].close) == (h4_bars[-1].open, h4_bars[-1].close)
        assert max(b.high for b in last) == h4_bars[-1].high and min(b.low for b in last) == h4_bars[-1].low
        assert all(b.low <= min(b.open, b.close) and b.high >= max(b.open, b.close) for b in bars)
        assert bars[1].time - bars[0].time == timedelta(hours=4) / n
    assert sample.candles("SPX500_USD", "D", 50, h.NOW)[-1].close > 1000
    assert sample.candles("EUR_USD", "H1", 40, h.NOW) == sample.candles("EUR_USD", "H1", 40, h.NOW)  # deterministic


def test_dashboard_code_cannot_place_orders():
    assert not hasattr(OandaTradeReader, "place_market_order") and not hasattr(OandaTradeReader, "_post")
    assert hasattr(OandaTrader, "place_market_order") and issubclass(OandaTrader, OandaTradeReader)
    with pytest.raises(ValueError):
        OandaTradeReader("token", "acct", "live")

    from pathlib import Path
    root = Path(__file__).resolve().parent.parent
    files = list((root / "agent_desk" / "analysis").glob("*.py")) + list((root / "dashboard").glob("*"))
    assert len(files) >= 8
    for path in files:
        if path.is_file():
            text = path.read_text(encoding="utf-8")
            for banned in ("OandaTrader", "place_market_order", "PaperBroker", ".post(", "requests.post", 'method: "POST"'):
                assert banned not in text, f"{path.name} mentions {banned}"
    assert "OandaTradeReader" in inspect.getsource(sources.DashboardData.open)


# ---------------------------------------------------------------- the local JSON endpoint


class StubSource:
    def chart(self, instrument, timeframe):
        if instrument != "EUR_USD":
            raise ValueError(f"{instrument} is not in the desk universe")
        if timeframe == "D":
            raise RuntimeError("boom")
        return {"instrument": instrument, "timeframe": timeframe, "candles": [{"time": 1, "open": 1, "high": 1, "low": 1, "close": 1}]}


def test_chart_endpoint_serves_json_on_localhost_only():
    server = chart_server.ChartServer(StubSource()).start()
    try:
        assert server.url.startswith("http://127.0.0.1:") and server.port > 0
        with urllib.request.urlopen(f"{server.url}/chart?pair=eur_usd&tf=h4", timeout=5) as resp:
            body = json.loads(resp.read())
            assert resp.headers["Access-Control-Allow-Origin"] == "*" and resp.headers["Cache-Control"] == "no-store"
        assert body["instrument"] == "EUR_USD" and body["timeframe"] == "H4" and len(body["candles"]) == 1

        for path, status in (("/chart?pair=AUD_USD&tf=H4", 400), ("/chart?pair=EUR_USD&tf=D", 500), ("/other", 404)):
            with pytest.raises(urllib.error.HTTPError) as err:
                urllib.request.urlopen(server.url + path, timeout=5)
            assert err.value.code == status and "error" in json.loads(err.value.read())
        with pytest.raises(urllib.error.HTTPError) as err:  # read only: nothing but GET is answered
            urllib.request.urlopen(urllib.request.Request(f"{server.url}/chart", data=b"{}", method="POST"), timeout=5)
        assert err.value.code == 501
    finally:
        server.stop()
