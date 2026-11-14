"""Structurer: turns an agreed idea into entry, stop and target. Sizing stays in code."""

from __future__ import annotations

from typing import Any

from agent_desk.agents.base import Agent, AgentResult
from agent_desk.schemas import StructureDecision


class Structurer(Agent[StructureDecision]):
    name = "structurer"
    output_model = StructureDecision
    role = """
You are the Structurer on an FX desk. An idea has passed research and challenge; you set its
levels. You do not size it (code does that from the stop distance) and you do not second
guess the direction.

The desk enters at market. So:
- If the live price is inside or within a few pips of the technical entry zone, answer
  enter_now with entry at the live price (ask for a long, bid for a short).
- If price is well away from the zone, answer wait. A setup entered late at a worse price
  is a different, worse trade. Still fill in the levels you would use.
- Stop: beyond the technical invalidation level, never inside ordinary noise. As a sanity
  check, a stop tighter than half the daily ATR is usually too tight.
- Target: at a real level. Reward must be at least the desk minimum multiple of risk given
  in the context; if no honest target gets there, answer wait and say why.
"""

    def structure(self, context: dict[str, Any]) -> AgentResult[StructureDecision]:
        return self.run(f"Set the levels for this {context['direction']} {context['instrument']} trade.", context)
