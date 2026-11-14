"""Per cycle token budget. Wraps any LLMClient; once the budget is spent, no new calls start."""

from __future__ import annotations

from agent_desk.llm.base import LLMClient, LLMResponse


class BudgetExceeded(RuntimeError):
    pass


class BudgetedLLM(LLMClient):
    def __init__(self, inner: LLMClient, max_tokens: int):
        self.inner = inner
        self.max_tokens = max_tokens
        self.used = 0

    @property
    def exhausted(self) -> bool:
        return self.used >= self.max_tokens

    def complete(self, **kwargs) -> LLMResponse:
        if self.exhausted:
            raise BudgetExceeded(f"cycle token budget spent ({self.used:,} of {self.max_tokens:,})")
        resp = self.inner.complete(**kwargs)
        self.used += resp.usage.input_tokens + resp.usage.output_tokens
        return resp
