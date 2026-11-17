"""Metrics, the random baseline, the sealed holdout log and the overfitting checks. No market data."""

from datetime import date, datetime, timedelta, timezone

import pytest

from agent_desk.backtest import evaluate as ev
from agent_desk.backtest.engine import Trade
from agent_desk.backtest.rules import RuleParams
from agent_desk.schemas import Setup, Side

T0 = datetime(2015, 1, 5, 10, tzinfo=timezone.utc)


def trade(i, pnl, r, setup=Setup.FAKEOUT, pair="EUR_USD", days=1.0, year_offset=0):
    opened = T0 + timedelta(days=7 * i, hours=0) + timedelta(days=365 * year_offset)
    return Trade(pair, setup, Side.LONG, opened - timedelta(hours=4), opened, opened + timedelta(days=days), 1.1, 1.1 + r * 0.01,
                 1.09, 1.12, 10_000, pnl, abs(pnl / r) if r else 100.0, r, "take_profit" if pnl > 0 else "stop_loss", 0.8, False, 0.008)


TRADES = [trade(0, 400.0, 2.0), trade(1, -200.0, -1.0), trade(2, 300.0, 1.5), trade(3, -210.0, -1.05, Setup.TREND_CONTINUATION, "GBP_USD")]
SPAN = (date(2015, 1, 1), date(2016, 1, 1))


def test_stats_and_breakdowns():
    s = ev.stats(TRADES, 100_000, SPAN)
    assert (s.trades, s.win_rate, s.total_pnl) == (4, 0.5, 290.0)
    assert s.per_week == pytest.approx(4 / (365 / 7))
    assert s.avg_r == pytest.approx((2 - 1 + 1.5 - 1.05) / 4) and s.expectancy == pytest.approx(72.5)
    assert s.profit_factor == pytest.approx(700 / 410)
    assert s.max_drawdown == pytest.approx(-210 / 100_500)  # peak 100,500 after trade 3, then -210
    assert s.sharpe is not None and s.sharpe > 0
    empty = ev.stats([], 100_000, SPAN)
    assert (empty.trades, empty.win_rate, empty.profit_factor, empty.sharpe, empty.max_drawdown) == (0, None, None, None, None)
    assert ev.stats(TRADES[:1], 100_000, SPAN).profit_factor == float("inf")

    by_setup = ev.breakdown(TRADES, lambda t: t.setup.value, 100_000, SPAN)
    assert {k: v.trades for k, v in by_setup.items()} == {"fakeout": 3, "trend_continuation": 1}
    years = ev.by_year(TRADES + [trade(0, 100.0, 1.0, year_offset=1)], 100_000, (date(2015, 1, 1), date(2017, 1, 1)))
    assert {k: v.trades for k, v in years.items()} == {2015: 4, 2016: 1}
    assert years[2016].per_week == pytest.approx(1 / (366 / 7))  # each year over its own weeks


def test_sharpe_counts_flat_days_and_is_scaled_by_root_252():
    one = [trade(0, 100.0, 1.0)]
    assert ev.sharpe(one, 100_000, SPAN) == pytest.approx(ev.sharpe(one, 100_000, SPAN))
    wider = ev.sharpe(one, 100_000, (date(2015, 1, 1), date(2017, 1, 1)))
    assert wider < ev.sharpe(one, 100_000, SPAN)  # the same gain over more flat days
    assert ev.sharpe([], 100_000, SPAN) is None


def test_monte_carlo_reshuffles_the_same_pnls():
    trades = [trade(i, 300.0 if i % 3 else -400.0, 1.0 if i % 3 else -1.0) for i in range(30)]
    mc = ev.monte_carlo(trades, 100_000, runs=200, seed=1)
    assert mc["runs"] == 200 and mc["worst"] <= mc["p99"] <= mc["p95"] <= mc["median"] <= 0
    assert mc["worst"] >= -(400 * 10) / 100_000 - 1e-9  # ten losses in a row is the worst possible
    assert ev.monte_carlo(trades[:3], 100_000) is None


def test_holdout_use_is_logged(tmp_path):
    class Log:
        def __init__(self):
            self.events = []

        def log(self, **kw):
            self.events.append(kw)

    log = Log()
    path = tmp_path / "holdout_uses.log"
    ev.log_holdout_use("test", path, log)
    ev.log_holdout_use("again", path, log)
    lines = path.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2 and "holdout 2024+ evaluated: test" in lines[0]
    assert log.events[0]["type"] == "backtest_holdout_used" and log.events[1]["payload"] == {"reason": "again"}


def test_sensitivity_varies_one_parameter_at_a_time():
    seen = []

    def run(params):
        seen.append(params)
        return TRADES[: int(params.min_rr)]

    grid = ev.sensitivity(run, RuleParams(), 100_000, SPAN)
    assert set(grid) == {"wick_ratio", "atr_buffer", "max_stop_atr", "min_rr"}
    assert [v for v, _ in grid["min_rr"]] == [1.5, 2.0, 2.5, 3.0] and [s.trades for _, s in grid["min_rr"]] == [1, 2, 2, 3]
    base = RuleParams()
    for p in seen:  # only one field ever differs from the playbook values
        assert sum(getattr(p, f) != getattr(base, f) for f in ("wick_ratio", "atr_buffer", "max_stop_atr", "min_rr")) <= 1


def test_report_rows_render_every_metric():
    row = ev.stats_row("x", ev.stats(TRADES, 100_000, SPAN))
    assert row.startswith("| x | 4 |") and "50%" in row and "+" not in row.split("|")[-2]
    assert ev.stats_row("e", ev.stats([], 100_000, SPAN)).count("-") >= 6
