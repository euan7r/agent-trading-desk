import pytest
from pydantic import ValidationError

from agent_desk.fx import conversion_pairs, pip_size, quote_to_account_rate
from agent_desk.schemas import Quote, Side, TradeIdea, TradeProposal


def test_pip_sizes():
    assert pip_size("EUR_USD") == 0.0001
    assert pip_size("USD_JPY") == 0.01


def test_conversion_to_gbp(quotes):
    assert quote_to_account_rate("GBP_USD", quotes, "USD") == 1.0
    # USD P&L into GBP is 1 / GBP_USD
    assert quote_to_account_rate("EUR_USD", quotes, "GBP") == pytest.approx(1 / 1.25005)
    # JPY P&L into GBP is 1 / GBP_JPY
    assert quote_to_account_rate("USD_JPY", quotes, "GBP") == pytest.approx(1 / 187.515)


def test_conversion_missing_pair_is_loud():
    with pytest.raises(KeyError):
        quote_to_account_rate("EUR_USD", {}, "GBP")


def test_conversion_pairs_for_gbp_account():
    assert conversion_pairs(["EUR_USD", "GBP_USD", "USD_JPY"], "GBP") == ["GBP_JPY"]


def test_quote_rejects_crossed_market():
    with pytest.raises(ValidationError):
        Quote(instrument="EUR_USD", bid=1.1, ask=1.0)


def test_idea_normalises_instrument():
    idea = TradeIdea(
        author="t", instrument="eur/usd", direction=Side.LONG,
        thesis="ECB hawkish surprise versus a softening Fed path.",
        invalidation="Daily close below 1.0750", conviction=0.6,
    )
    assert idea.instrument == "EUR_USD"


def test_proposal_levels_must_be_consistent():
    with pytest.raises(ValidationError):
        TradeProposal(
            idea_id="i", instrument="EUR_USD", side=Side.LONG, units=10_000,
            entry_price=1.08, stop_loss=1.09, take_profit=1.10, conviction=0.7,
        )
    p = TradeProposal(
        idea_id="i", instrument="EUR_USD", side=Side.SHORT, units=10_000,
        entry_price=1.08, stop_loss=1.09, take_profit=1.06, conviction=0.7,
    )
    assert p.reward_to_risk == pytest.approx(2.0)
