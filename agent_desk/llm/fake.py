"""A scripted LLM for tests and offline dry runs. Costs nothing."""

from __future__ import annotations

from collections import deque

from agent_desk.llm.base import LLMClient, LLMResponse, Message, ToolSpec


class FakeLLM(LLMClient):
    """Returns pre-written responses in order and records every call."""

    def __init__(self, responses: list[LLMResponse]):
        self._responses = deque(responses)
        self.calls: list[dict] = []

    def complete(self, *, model, system, messages, tools, max_tokens) -> LLMResponse:
        self.calls.append(
            {
                "model": model,
                "system": system,
                "messages": [Message(m.role, list(m.content)) for m in messages],
                "tools": [t.name for t in tools],
            }
        )
        if not self._responses:
            raise RuntimeError("FakeLLM ran out of scripted responses")
        return self._responses.popleft()
