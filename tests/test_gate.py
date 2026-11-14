import pytest

from agent_desk.config import GateSettings
from agent_desk.gate import consensus_gate
from agent_desk.schemas import Bias, GateOutcome, Side

L, S, N = Bias.LONG, Bias.SHORT, Bias.NEUTRAL


@pytest.mark.parametrize("bias,side", [(L, Side.LONG), (S, Side.SHORT)])
def test_both_agree_full_size(bias, side):
    d = consensus_gate("EUR_USD", bias, bias)
    assert (d.outcome, d.direction, d.size_multiplier, d.trade) == (GateOutcome.AGREE, side, 1.0, True)


@pytest.mark.parametrize("bias,side", [(L, Side.LONG), (S, Side.SHORT)])
def test_macro_alone_half_size(bias, side):
    d = consensus_gate("EUR_USD", bias, N)
    assert (d.outcome, d.direction, d.size_multiplier, d.trade) == (GateOutcome.MACRO_ONLY, side, 0.5, True)


@pytest.mark.parametrize("bias", [L, S])
def test_technical_alone_no_trade(bias):
    d = consensus_gate("EUR_USD", N, bias)
    assert (d.outcome, d.direction, d.size_multiplier, d.trade) == (GateOutcome.TECHNICAL_ONLY, None, 0.0, False)


@pytest.mark.parametrize("macro,tech", [(L, S), (S, L)])
def test_opposite_directions_is_a_conflict(macro, tech):
    d = consensus_gate("EUR_USD", macro, tech)
    assert (d.outcome, d.trade) == (GateOutcome.CONFLICT, False)
    assert "vs" in d.reason


def test_both_neutral():
    assert consensus_gate("EUR_USD", N, N).outcome is GateOutcome.NO_VIEW


def test_multipliers_come_from_settings_and_never_exceed_one():
    s = GateSettings(agree_multiplier=3.0, macro_only_multiplier=0.25)
    assert consensus_gate("EUR_USD", L, L, s).size_multiplier == 1.0
    assert consensus_gate("EUR_USD", L, N, s).size_multiplier == 0.25
