"""The consensus gate: who has to agree before the desk trades, and at what size.

Rules (confirmed by Euan, 14 Nov 2026):
- Macro and technical agree            → trade, full size.
- Macro has a view, technical neutral  → trade, half size.
- Technical has a view, macro neutral  → no trade, logged.
- Opposite directions                  → no trade, logged as a conflict.

Plain code. No agent can talk its way past it.
"""

from __future__ import annotations

from agent_desk.config import GateSettings
from agent_desk.schemas import Bias, GateDecision, GateOutcome


def consensus_gate(instrument: str, macro: Bias, technical: Bias, settings: GateSettings | None = None) -> GateDecision:
    s = settings or GateSettings()

    def decide(outcome: GateOutcome, direction: Bias | None, mult: float, reason: str) -> GateDecision:
        return GateDecision(
            instrument=instrument,
            outcome=outcome,
            direction=direction.side if direction else None,
            size_multiplier=min(max(mult, 0.0), 1.0),
            reason=reason,
        )

    if macro is Bias.NEUTRAL and technical is Bias.NEUTRAL:
        return decide(GateOutcome.NO_VIEW, None, 0.0, "macro and technical both neutral")
    if macro is Bias.NEUTRAL:
        return decide(GateOutcome.TECHNICAL_ONLY, None, 0.0, f"technical {technical.value} without macro support: no trade")
    if technical is Bias.NEUTRAL:
        return decide(
            GateOutcome.MACRO_ONLY, macro, s.macro_only_multiplier,
            f"macro {macro.value}, technical neutral: {s.macro_only_multiplier:g}x size",
        )
    if macro is technical:
        return decide(GateOutcome.AGREE, macro, s.agree_multiplier, f"macro and technical both {macro.value}: {s.agree_multiplier:g}x size")
    return decide(GateOutcome.CONFLICT, None, 0.0, f"macro {macro.value} vs technical {technical.value}: no trade")
