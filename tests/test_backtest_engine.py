"""The rules and the engine: no lookahead, parity with the live desk, exits resolved on 1 hour bars."""

import random
from datetime import datetime, timedelta, timezone

import pytest

from agent_desk import features as feat
from agent_desk.backtest import engine as eng
from agent_desk.backtest.data import Bar
from agent_desk.backtest.rules import PairRules, RuleParams, Signal, daily_view, nearest_level, session_ok
from agent_desk.config import Settings
from agent_desk.orchestrator import conviction_scale, round_units
from agent_desk.risk import RiskEngine, size_for_risk
from agent_desk.schemas import Candle, Setup, Side

UTC = timezone.utc
T0 = datetime(2015, 1, 4, 22, 0, tzinfo=UTC)  # a Sunday 22:00 UTC: the daily candle boundary in winter


def bar(t, o, h, l, c, spread=0.0001):
    half = spread / 2
    return Bar(t, (o - half, h - half, l - half, c - half), (o + half, h + half, l + half, c + half))


def synthetic(days=400, seed=1, spread=0.0001):
    """A random walk with some trend, as daily, 4 hour and 1 hour bid/ask bars that tile each other exactly."""
    rng = random.Random(seed)
    price, h1 = 1.1, []
    t = T0
    for d in range(days):
        if t.weekday() == 5:  # skip Saturday 22:00 -> Sunday 22:00
            t += timedelta(days=1)
        drift = 0.0004 * (1 if (d // 40) % 2 == 0 else -1)
        for hour in range(24):
            nxt = price + drift / 24 + rng.gauss(0, 0.0006)
            hi, lo = max(price, nxt) + abs(rng.gauss(0, 0.0003)), min(price, nxt) - abs(rng.gauss(0, 0.0003))
            h1.append(bar(t + timedelta(hours=hour), price, hi, lo, nxt, spread))
            price = nxt
        t += timedelta(days=1)
    return rollup(h1, 24), rollup(h1, 4), h1


def rollup(bars, n):
    out = []
    for i in range(0, len(bars) - n + 1, n):
        part = bars[i:i + n]
        out.append(Bar(part[0].time,
                       (part[0].bid[0], max(b.bid[1] for b in part), min(b.bid[2] for b in part), part[-1].bid[3]),
                       (part[0].ask[0], max(b.ask[1] for b in part), min(b.ask[2] for b in part), part[-1].ask[3])))
    return out


@pytest.fixture(scope="module")
def market():
    d, h4, h1 = synthetic()
    g_d, g_h4, g_h1 = synthetic(seed=7)  # GBP_USD, needed to convert EUR_USD P&L into GBP
    return {"EUR_USD": d, "GBP_USD": g_d}, {"EUR_USD": h4, "GBP_USD": g_h4}, {"EUR_USD": h1, "GBP_USD": g_h1}


# ---------------------------------------------------------------- rules


def test_daily_view_comes_from_the_live_feature_code(market):
    daily = [b.mid for b in market[0]["EUR_USD"]][:300]
    view = daily_view(daily, RuleParams(), Settings().features, "EUR_USD")
    live = feat.timeframe_features("EUR_USD", daily[-250:], params=Settings().features.model_copy(
        update={"pin_bar_wick_ratio": 2 / 3, "pin_bar_lookback": 1}))
    assert view.features == live  # the backtest reads exactly what the Technical agent is given
    assert view.atr == live["atr"] and view.trend == live["trend"] and view.range_high == live["levels"]["range_high"]
    assert view.prev_high == daily[-2].high and view.time == daily[-1].time
    assert daily_view(daily[:5], RuleParams()) is None


def test_nearest_level_and_sessions():
    assert nearest_level([1.0, 1.2, 1.3], 1.1, above=True) == 1.2 and nearest_level([1.0, 1.2], 1.1, above=False) == 1.0
    assert nearest_level([1.0], 1.1, above=True) is None
    assert session_ok(datetime(2026, 11, 16, 10, 0, tzinfo=UTC))        # Monday 10:00 UK
    assert not session_ok(datetime(2026, 11, 16, 2, 0, tzinfo=UTC))     # Tokyo only
    assert not session_ok(datetime(2026, 11, 20, 18, 0, tzinfo=UTC))    # Friday 18:00 UK
    assert session_ok(datetime(2026, 11, 20, 14, 0, tzinfo=UTC))        # Friday 14:00 UK


def test_rules_emit_signals_with_sane_levels(market):
    daily, h4 = [b.mid for b in market[0]["EUR_USD"]], [b.mid for b in market[1]["EUR_USD"]]
    rules = PairRules("EUR_USD", daily, RuleParams(), Settings().features)
    for b in h4:
        rules.feed(b)
    assert rules.signals, "the synthetic market should produce some signals"
    for s in rules.signals:
        assert s.time in {b.time for b in h4} and 0.6 <= s.conviction <= 0.85
        if s.side is Side.LONG:
            assert s.stop < s.target
        else:
            assert s.stop > s.target
        assert abs(s.stop - [b for b in h4 if b.time == s.time][0].close) <= 1.5 * s.daily_atr * 1.0001
    assert {s.setup for s in rules.signals} <= {Setup.FAKEOUT, Setup.PIN_BAR_REJECTION, Setup.TREND_CONTINUATION}


def test_no_lookahead_changing_future_bars_never_changes_past_signals(market):
    daily, h4 = market[0]["EUR_USD"], market[1]["EUR_USD"]
    d_mid, h4_mid = [b.mid for b in daily], [b.mid for b in h4]
    base = PairRules("EUR_USD", d_mid, RuleParams(), Settings().features)
    for b in h4_mid:
        base.feed(b)
    cut = h4_mid[len(h4_mid) * 2 // 3].time

    # every bar after the cut is replaced by something wild: the past must not notice
    rng = random.Random(3)
    twisted_h4 = [b if b.time <= cut else b.model_copy(update={"open": b.open + rng.uniform(-0.05, 0.05), "close": b.close - 0.03,
                                                                   "high": b.high + 0.06, "low": b.low - 0.06}) for b in h4_mid]
    twisted_d = [b if b.time + timedelta(hours=20) <= cut else b.model_copy(update={"high": b.high + 0.1, "low": b.low - 0.1,
                                                                                      "close": b.close + 0.08}) for b in d_mid]
    other = PairRules("EUR_USD", twisted_d, RuleParams(), Settings().features)
    for b in twisted_h4:
        other.feed(b)
    before = [s for s in base.signals if s.time <= cut]
    assert before and [s for s in other.signals if s.time <= cut] == before
    assert base.signals != other.signals  # the future did change, so the two runs differ after the cut

    # and truncating the data gives the same signals as the full run up to the truncation point
    short = PairRules("EUR_USD", [b for b in d_mid if b.time + timedelta(hours=20) <= cut], RuleParams(), Settings().features)
    for b in h4_mid:
        if b.time <= cut:
            short.feed(b)
    assert short.signals == before


def test_engine_trades_are_decided_before_their_entry_and_sized_like_the_desk(market):
    s = Settings()
    daily, h4, h1 = market
    r = eng.run_backtest(s, daily, h4, h1, ["EUR_USD"])
    assert r.trades and r.start_equity == 100_000
    for t in r.trades:
        assert t.signal_time < t.entry_time <= t.exit_time
        assert t.reason in {"stop_loss", "take_profit", "end_of_data"}
        bar = next(b for b in h4["EUR_USD"] if b.time == t.entry_time)
        slip = s.execution.slippage_pips * 0.0001
        assert t.entry == pytest.approx(bar.ask[0] + slip if t.side is Side.LONG else bar.bid[0] - slip)
        assert session_ok(t.entry_time)
        if t.reason == "stop_loss":
            assert t.r_multiple == pytest.approx(-1 - slip / abs(t.entry - t.stop), rel=1e-6)
        elif t.reason == "take_profit":
            assert t.r_multiple >= 2.0 - 1e-9
    # no two trades on the same pair overlap
    for a, b in zip(r.trades, r.trades[1:]):
        assert a.exit_time <= b.entry_time
    # equity is the running sum of P&L
    assert r.equity[-1][1] == pytest.approx(100_000 + sum(t.pnl for t in r.trades))


def test_parity_sizing_and_risk_checks_are_the_desk_s_own(market):
    """The units of every trade equal what the orchestrator's formula gives, and every trade passed RiskEngine."""
    s = Settings()
    daily, h4, h1 = market
    r = eng.run_backtest(s, daily, h4, h1, ["EUR_USD"])
    engine = RiskEngine(s.risk, s.account.currency)
    equity = 100_000.0
    for t in r.trades:
        gbp_usd = next(b for b in reversed(h4["GBP_USD"]) if b.time <= t.entry_time)
        conv = 1 / ((gbp_usd.bid[3] + gbp_usd.ask[3]) / 2)
        expected = round_units(
            size_for_risk(equity, s.risk.max_risk_per_trade_pct, abs(t.entry - t.stop), conv, s.structure.lot_step)
            * conviction_scale(t.conviction, s.risk.min_conviction, s.structure.min_conviction_scale), s.structure.lot_step)
        assert t.units == expected
        assert t.initial_risk <= equity * s.risk.max_risk_per_trade_pct / 100 * 1.0001
        assert abs(t.entry - t.stop) <= s.risk.max_stop_atr * t.daily_atr * 1.0001
        assert abs(t.target - t.entry) / abs(t.entry - t.stop) >= s.risk.min_reward_to_risk - 1e-9
        equity += t.pnl
    assert all("REJECTED" in x.why or x.why for x in r.rejected)


def test_resolve_exit_checks_bid_for_longs_ask_for_shorts_and_stop_first():
    t = T0
    h1 = [bar(t, 1.1000, 1.1010, 1.0990, 1.1005),
          bar(t + timedelta(hours=1), 1.1005, 1.1060, 1.0940, 1.1000),   # both the stop and the target inside one bar
          bar(t + timedelta(hours=2), 1.1000, 1.1100, 1.0995, 1.1090)]
    slip = 0.00002
    j, px, why = eng.resolve_exit(Side.LONG, 1.0950, 1.1050, h1, 0, slip)
    assert (j, why) == (1, "stop_loss") and px == pytest.approx(1.0950 - slip)
    j, px, why = eng.resolve_exit(Side.LONG, 1.0900, 1.1050, h1, 0, slip)
    assert (j, px, why) == (1, 1.1050, "take_profit")
    # a short is closed at the ask: the ask high of bar 1 is 1.10605, so a 1.1060 stop is hit
    j, _, why = eng.resolve_exit(Side.SHORT, 1.1060, 1.0900, h1, 0, slip)
    assert (j, why) == (1, "stop_loss")
    # the bid low of bar 0 is 1.09895: a 1.0990 long stop is hit on the entry bar itself
    assert eng.resolve_exit(Side.LONG, 1.0990, 1.2, h1, 0, slip)[0] == 0
    assert eng.resolve_exit(Side.LONG, 1.0, 1.2, h1, 0, slip)[2] == "end_of_data"


def test_engine_is_deterministic_and_respects_the_window(market):
    s = Settings()
    daily, h4, h1 = market
    a = eng.run_backtest(s, daily, h4, h1, ["EUR_USD"])
    b = eng.run_backtest(s, daily, h4, h1, ["EUR_USD"])
    assert a.trades == b.trades
    mid = h4["EUR_USD"][len(h4["EUR_USD"]) // 2].time
    early = eng.run_backtest(s, daily, h4, h1, ["EUR_USD"], end=mid)
    assert early.trades and all(t.signal_time < mid for t in early.trades)
    late = eng.run_backtest(s, daily, h4, h1, ["EUR_USD"], start=mid)
    assert all(t.signal_time >= mid for t in late.trades)
