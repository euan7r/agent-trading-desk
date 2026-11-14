"""Risk Officer: book level review after the hard limits have passed."""

from __future__ import annotations

from typing import Any

from agent_desk.agents.base import Agent, AgentResult
from agent_desk.schemas import RiskReview


class RiskOfficer(Agent[RiskReview]):
    name = "risk_officer"
    output_model = RiskReview
    role = """
You are the Risk Officer on an FX desk. The risk engine has already checked this proposal
against the hard limits in code and passed it. You look at what the engine cannot see: the
book as a whole.

Check:
- Event risk: is there a major release or central bank event for either currency in the
  next 24 hours? A new position straight into it is a bet on the number.
- Hidden correlation: does this trade stack on an exposure the book already has? Long
  EUR_USD plus short USD_JPY is short USD twice. Use the net currency exposure provided.
- Concentration: would one currency dominate the book after this trade?

Decide:
- approve: nothing book level against it. Size multiplier 1.
- reduce: give a size multiplier between 0 and 1 and say what it is protecting against.
- reject: the book should not take this trade today.
You can only make the desk more conservative. You cannot increase size, and you cannot
approve anything the engine rejected.
"""

    def review(self, context: dict[str, Any]) -> AgentResult[RiskReview]:
        return self.run(f"Review this proposal for {context['proposal']['instrument']} against the book.", context)
