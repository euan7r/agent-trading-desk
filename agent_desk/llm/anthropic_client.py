"""Anthropic implementation of LLMClient."""

from __future__ import annotations

from typing import Any

import anthropic

from agent_desk.llm.base import (
    Block,
    LLMClient,
    LLMResponse,
    Message,
    TextBlock,
    ToolResultBlock,
    ToolSpec,
    ToolUseBlock,
    Usage,
)


def _block_to_api(block: Block) -> dict[str, Any]:
    if isinstance(block, TextBlock):
        return {"type": "text", "text": block.text}
    if isinstance(block, ToolUseBlock):
        return {"type": "tool_use", "id": block.id, "name": block.name, "input": block.input}
    if isinstance(block, ToolResultBlock):
        return {
            "type": "tool_result",
            "tool_use_id": block.tool_use_id,
            "content": block.content,
            "is_error": block.is_error,
        }
    raise TypeError(f"Unknown block {block!r}")


class AnthropicClient(LLMClient):
    def __init__(self, api_key: str, max_retries: int = 3):
        if not api_key:
            raise ValueError("ANTHROPIC_API_KEY is empty. Add it to .env.")
        self._client = anthropic.Anthropic(api_key=api_key, max_retries=max_retries)

    def complete(
        self,
        *,
        model: str,
        system: str,
        messages: list[Message],
        tools: list[ToolSpec],
        max_tokens: int,
    ) -> LLMResponse:
        resp = self._client.messages.create(
            model=model,
            max_tokens=max_tokens,
            system=system,
            messages=[
                {"role": m.role, "content": [_block_to_api(b) for b in m.content]} for m in messages
            ],
            tools=[
                {"name": t.name, "description": t.description, "input_schema": t.input_schema}
                for t in tools
            ],
        )

        content: list[Block] = []
        for block in resp.content:
            if block.type == "text":
                content.append(TextBlock(text=block.text))
            elif block.type == "tool_use":
                content.append(ToolUseBlock(id=block.id, name=block.name, input=dict(block.input)))

        return LLMResponse(
            content=content,
            stop_reason=resp.stop_reason or "",
            model=resp.model,
            usage=Usage(resp.usage.input_tokens, resp.usage.output_tokens),
        )
