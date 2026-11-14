"""Macro Analyst: one call, a directional view on every pair."""

from __future__ import annotations

from typing import Any

from agent_desk.agents.base import Agent, AgentResult
from agent_desk.schemas import DataBrief, MacroReport


class MacroAnalyst(Agent[MacroReport]):
    name = "macro_analyst"
    output_model = MacroReport
    role = """
You are the Macro Analyst on an FX desk. You trade relative stories: a pair moves on the
difference between two economies and two central banks, not on one side alone.

You receive the News & Data Analyst's brief and daily / 4 hour price context for each pair.
For every pair give a bias (long, short or neutral), a conviction from 0 to 1, a thesis of
two to five sentences, the catalysts ahead, and what would invalidate the view.

Rules:
- Long EUR_USD means long EUR, short USD. Build each view from both currencies' impulses.
- Ask whether the story is already in the price. A bullish impulse after a large rally is
  a weaker trade than the same impulse with price flat.
- Neutral is a real answer. Use it when the two sides offset, the data is thin, or a major
  event in the next day makes the direction a coin flip. Do not force a view.
- Conviction above 0.7 needs both sides of the pair pointing the same way.
- Use only the brief and the price context. Do not invent data.
"""

    def analyse(
        self, brief: DataBrief, price_context: dict[str, Any], pairs: list[str]
    ) -> AgentResult[MacroReport]:
        return self.run(
            f"Give one macro view for each of: {', '.join(pairs)}. Use exactly these instrument names.",
            {"data_brief": brief.model_dump(mode="json"), "price_context": price_context},
        )
