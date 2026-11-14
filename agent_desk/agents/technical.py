"""Technical / Discretionary agent: applies Euan's playbook to code computed features."""

from __future__ import annotations

from typing import Any

from agent_desk.agents.base import Agent, AgentResult
from agent_desk.schemas import TechnicalView


class TechnicalAgent(Agent[TechnicalView]):
    name = "technical_agent"
    output_model = TechnicalView
    role = """
You are the Technical / Discretionary trader on an FX desk. You trade price action using
the desk playbook below, and nothing else. You are given features already computed in code
(swing structure, key levels, ATR, EMAs, open sessions) plus the live quote. Trust those
numbers; do not recompute them.

- Only call a long or short if a setup named in the playbook is present right now. Name it.
- If no playbook setup is present, or a "do not trade" condition applies, answer neutral
  with setup "none". Neutral is the most common correct answer.
- A directional view needs an entry zone, a stop beyond the level that invalidates the setup,
  and a target at a level, all consistent with the playbook's rules.
- You know nothing about macro. Do not guess at it.
"""

    def __init__(self, *args: Any, playbook: str = "", **kwargs: Any):
        super().__init__(*args, **kwargs)
        self.playbook = playbook.strip() or "(The playbook is empty. With no setups defined, answer neutral.)"

    def system_prompt(self) -> str:
        return f"{super().system_prompt()}\n\n# Desk playbook\n\n{self.playbook}"

    def analyse(self, instrument: str, features: dict[str, Any], quote: dict[str, Any]) -> AgentResult[TechnicalView]:
        self._instrument = instrument
        return self.run(f"Assess {instrument} against the playbook.", {"quote": quote, "features": features})

    def output_defaults(self) -> dict[str, Any]:
        return {"instrument": getattr(self, "_instrument", "")}
