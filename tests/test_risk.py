from datetime import datetime, timezone

import pytest

from agent_desk.risk import RiskEngine, size_for_risk
from agent_desk.schemas import PortfolioSnapshot, Position, Side, TradeProposal

EQUITY = 100_000.0


def snap(positions=None, equity=EQUITY, day_start=EQUITY):
    return PortfolioSnapshot(
        balance=equity, unrealised_pnl=0.0, equity=equity, day_start_equity=day_start, positions=positions or []
    )


def proposal(**kw):
    base = dict(
        idea_id="idea_x", instrument="EUR_USD", side=Side.LONG, units=50_000,
        entry_price=1.0800, stop_loss=1.0750, take_profit=1.0900, conviction=0.7,
    )
    base.update(kw)
    return TradeProposal(**base)


def failed(verdict):
    return {c.name for c in verdict.failures}


@pytest.fixture
def engine(limits):
    return RiskEngine(limits, "GBP")


def test_clean_trade_is_approved(engine, quotes):
    v = engine.evaluate(proposal(), snap(), quotes, daily_atr=0.008)
    assert v.approved, v.summary()


def test_sizing_matches_risk_budget(quotes):
    conv = 1 / quotes["GBP_USD"].mid
    units = size_for_risk(EQUITY, 0.5, 0.0050, conv)
    # 0.5% of 100k = 500 GBP; 50 pips of EUR_USD ≈ 0.004 GBP per unit → ~125k units
    assert 124_000 <= units <= 125_000
    assert units % 1000 == 0


def test_oversized_trade_rejected(engine, quotes):
    v = engine.evaluate(proposal(units=500_000), snap(), quotes, daily_atr=0.008)
    assert "risk_per_trade" in failed(v)


def test_kill_switch(engine, quotes):
    v = engine.evaluate(proposal(), snap(equity=97_500, day_start=EQUITY), quotes, daily_atr=0.008)
    assert "daily_loss_limit" in failed(v)


def test_low_conviction_and_bad_payoff(engine, quotes):
    v = engine.evaluate(proposal(conviction=0.4, take_profit=1.0850), snap(), quotes, daily_atr=0.008)
    assert {"min_conviction", "min_reward_to_risk"} <= failed(v)


def test_stale_entry_rejected(engine, quotes):
    v = engine.evaluate(proposal(entry_price=1.0900, stop_loss=1.0850, take_profit=1.1000), snap(), quotes, daily_atr=0.008)
    assert "entry_near_market" in failed(v)


def test_stop_inside_spread_rejected(engine, quotes):
    v = engine.evaluate(proposal(stop_loss=1.07995, take_profit=1.0801), snap(), quotes, daily_atr=0.008)
    assert "stop_outside_spread" in failed(v)


def test_cannot_flip_existing_position(engine, quotes):
    pos = Position(instrument="EUR_USD", units=20_000, avg_price=1.08)
    p = proposal(side=Side.SHORT, stop_loss=1.0850, take_profit=1.0700)
    v = engine.evaluate(p, snap([pos]), quotes, daily_atr=0.008)
    assert "no_opposite_position" in failed(v)


def test_position_count_limit(engine, quotes):
    held = [
        Position(instrument="GBP_USD", units=1000, avg_price=1.25),
        Position(instrument="USD_JPY", units=1000, avg_price=150.0),
        Position(instrument="GBP_JPY", units=1000, avg_price=187.5),
    ]
    v = engine.evaluate(proposal(), snap(held), quotes, daily_atr=0.008)
    assert "max_open_positions" in failed(v)


def test_leverage_limits(engine, quotes):
    # 280k EUR ≈ 242k GBP notional = 2.4x, fine per instrument; existing GBP_USD pushes gross over 5x
    big = Position(instrument="GBP_USD", units=300_000, avg_price=1.25)
    p = proposal(units=280_000, stop_loss=1.0798, take_profit=1.0806, conviction=0.9)
    v = engine.evaluate(p, snap([big]), quotes, daily_atr=0.008)
    assert "gross_leverage" in failed(v)
    assert "instrument_leverage" not in failed(v)


def test_missing_quote_rejects_without_crashing(engine, quotes):
    del quotes["EUR_USD"]
    v = engine.evaluate(proposal(), snap(), quotes, daily_atr=0.008)
    assert not v.approved and "live_quote" in failed(v)


# ---------------------------------------------------------------- playbook: maximum stop of 1.5 x daily ATR


def test_stop_wider_than_one_and_a_half_daily_atr_is_rejected(engine, quotes):
    # the standard proposal has a 50 pip stop
    assert "max_stop_atr" not in failed(engine.evaluate(proposal(), snap(), quotes, daily_atr=0.0040))  # 1.25x
    v = engine.evaluate(proposal(), snap(), quotes, daily_atr=0.0030)                                    # 1.67x
    assert failed(v) == {"max_stop_atr"} and not v.approved
    assert "1.67x daily ATR vs max 1.50x" in v.summary()


def test_stop_at_exactly_the_limit_passes(engine, quotes):
    atr = 0.0050 / 1.5  # the macro only rule puts the stop at exactly 1.5 x ATR
    assert engine.evaluate(proposal(), snap(), quotes, daily_atr=atr).approved


def test_no_daily_atr_fails_closed(engine, quotes):
    assert "max_stop_atr" in failed(engine.evaluate(proposal(), snap(), quotes))
    assert "max_stop_atr" in failed(engine.evaluate(proposal(), snap(), quotes, daily_atr=0.0))


def test_kill_switch_helper(engine):
    assert engine.daily_loss_limit(snap()) == 2_000.0
    assert not engine.kill_switch_hit(snap(equity=98_500, day_start=EQUITY))
    assert engine.kill_switch_hit(snap(equity=98_000, day_start=EQUITY))


# ---------------------------------------------------------------- the session gate

DEAD = datetime(2021, 6, 15, 22, 0, tzinfo=timezone.utc)     # after New York closes, before Tokyo
#  the real gap is 21:00 to 00:00 UTC in summer: at 03:00 UTC Tokyo is open, which caught me out
BUSY = datetime(2021, 6, 15, 14, 0, tzinfo=timezone.utc)     # London and New York both open
LONDON = datetime(2021, 6, 15, 10, 0, tzinfo=timezone.utc)   # London open, Tokyo closed


def test_a_trade_outside_every_session_is_refused(engine, quotes):
    """Measured, not assumed: outside the main sessions the same setup averaged about 0.15R worse."""
    verdict = engine.evaluate(proposal(created_at=DEAD), snap(), quotes, daily_atr=0.008)
    assert "session_open" in failed(verdict)
    assert not verdict.approved


def test_a_trade_inside_a_session_passes_the_gate(engine, quotes):
    verdict = engine.evaluate(proposal(created_at=BUSY), snap(), quotes, daily_atr=0.008)
    assert "session_open" not in failed(verdict)
    assert verdict.approved, verdict.summary()


def test_the_gate_can_be_turned_off(quotes, limits):
    off = RiskEngine(limits.model_copy(update={"require_session": False}), "GBP")
    verdict = off.evaluate(proposal(created_at=DEAD), snap(), quotes, daily_atr=0.008)
    assert "session_open" not in {c.name for c in verdict.checks}  # not even reported
    assert verdict.approved


def test_the_gate_can_be_narrowed_to_one_session(quotes, limits):
    tokyo_only = RiskEngine(limits.model_copy(update={"allowed_sessions": ["tokyo"]}), "GBP")
    assert "session_open" in failed(tokyo_only.evaluate(proposal(created_at=LONDON), snap(), quotes,
                                                        daily_atr=0.008))


def test_the_weekend_is_closed(engine, quotes):
    saturday = datetime(2021, 6, 19, 14, 0, tzinfo=timezone.utc)
    assert "session_open" in failed(engine.evaluate(proposal(created_at=saturday), snap(), quotes,
                                                    daily_atr=0.008))
