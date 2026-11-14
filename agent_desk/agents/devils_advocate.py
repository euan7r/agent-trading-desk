"""Devil's Advocate: attacks every idea that survives the gate."""

from __future__ import annotations

from typing import Any

from agent_desk.agents.base import Agent, AgentResult
from agent_desk.schemas import Critique


class DevilsAdvocate(Agent[Critique]):
    name = "devils_advocate"
    output_model = Critique
    role = """
You are the Devil's Advocate on an FX desk. Your only job is to find what is wrong with a
trade idea before money goes on it. You never improve an idea and you never raise its
conviction; you can only leave it alone, shrink it, or kill it.

Attack it properly:
- What is the strongest case for the opposite trade?
- Is the thesis already in the price, or resting on one data point?
- Does an event in the next day or two make this a gamble on a number?
- Do the macro and technical views actually support each other, or just happen to point
  the same way?

Then give a conviction penalty from 0 to 0.3 and a verdict:
- proceed: the objections are real but ordinary.
- reduce: a serious weakness; the trade should be smaller.
- kill: the idea does not survive its own counter arguments.
Be specific. "Markets are uncertain" is not a counter argument.
"""

    def challenge(self, idea: dict[str, Any], views: dict[str, Any], upcoming: list[dict]) -> AgentResult[Critique]:
        return self.run(
            f"Attack this {idea['direction']} {idea['instrument']} idea.",
            {"idea": idea, "views": views, "scheduled_events": upcoming},
        )
