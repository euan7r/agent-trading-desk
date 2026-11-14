"""The Agent base class: role prompt + tools + typed output + a tool calling loop.

How a run works:
1. The agent gets a task as a user message.
2. The model may call any of its tools; results go back as tool results.
3. To finish, it must call `submit_result` with arguments matching the agent's
   output model. Invalid output is sent back as an error so the model can fix it.
4. If it hasn't produced valid output within `max_steps` turns, the run fails
   loudly rather than passing junk downstream.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from typing import Any, ClassVar, Generic, TypeVar

from pydantic import BaseModel, ValidationError

from agent_desk.llm.base import (
    LLMClient,
    Message,
    TextBlock,
    ToolResultBlock,
    ToolSpec,
    Usage,
)
from agent_desk.tools import Tool, inline_schema

OutputT = TypeVar("OutputT", bound=BaseModel)

SUBMIT_TOOL = "submit_result"
AUTO_FIELDS = {"id", "created_at"}


class AgentFailed(RuntimeError):
    pass


@dataclass
class AgentResult(Generic[OutputT]):
    output: OutputT
    usage: Usage
    steps: int
    seconds: float
    transcript: list[Message] = field(repr=False, default_factory=list)


class Agent(Generic[OutputT]):
    """Subclass this and set name, role and output_model."""

    name: ClassVar[str] = "agent"
    desk: ClassVar[str] = "fx"
    role: ClassVar[str] = ""
    output_model: ClassVar[type[BaseModel]]

    def __init__(
        self,
        llm: LLMClient,
        model: str,
        tools: list[Tool] | None = None,
        max_steps: int = 8,
        max_tokens: int = 2048,
        event_log=None,
    ):
        self.llm = llm
        self.model = model
        self.tools = {t.name: t for t in (tools or [])}
        self.max_steps = max_steps
        self.max_tokens = max_tokens
        self.event_log = event_log

    # ------------------------------------------------------------ hooks

    def output_defaults(self) -> dict[str, Any]:
        """Fields the code fills in, so the model never has to (or gets to)."""
        return {}

    def system_prompt(self) -> str:
        return (
            f"{self.role.strip()}\n\n"
            f"When you have finished, call the `{SUBMIT_TOOL}` tool exactly once with your result. "
            "Base every claim on tool output or the task context. If data is missing, say so "
            "in your result rather than guessing."
        )

    # ------------------------------------------------------------ loop

    def _submit_spec(self) -> ToolSpec:
        drop = AUTO_FIELDS | set(self.output_defaults())
        return ToolSpec(
            SUBMIT_TOOL,
            f"Submit your final {self.output_model.__name__}. Ends your turn.",
            inline_schema(self.output_model, drop=drop),
        )

    def run(self, task: str, context: dict[str, Any] | None = None) -> AgentResult[OutputT]:
        started = time.monotonic()
        prompt = task
        if context:
            prompt += "\n\nContext:\n" + json.dumps(context, indent=2, default=str)

        messages = [Message("user", [TextBlock(prompt)])]
        specs = [t.spec() for t in self.tools.values()] + [self._submit_spec()]
        usage = Usage()

        for step in range(1, self.max_steps + 1):
            resp = self.llm.complete(
                model=self.model,
                system=self.system_prompt(),
                messages=messages,
                tools=specs,
                max_tokens=self.max_tokens,
            )
            usage = usage + resp.usage
            self._log_usage(resp.model, resp.usage)
            messages.append(Message("assistant", resp.content))

            if not resp.tool_calls:
                messages.append(
                    Message("user", [TextBlock(f"Call `{SUBMIT_TOOL}` with your result to finish.")])
                )
                continue

            results: list[ToolResultBlock] = []
            for call in resp.tool_calls:
                if call.name == SUBMIT_TOOL:
                    try:
                        output = self.output_model.model_validate(
                            {**call.input, **self.output_defaults()}
                        )
                    except ValidationError as exc:
                        results.append(ToolResultBlock(call.id, _short_errors(exc), is_error=True))
                        continue
                    result = AgentResult(output, usage, step, time.monotonic() - started, messages)
                    self._log_output(result)
                    return result

                tool = self.tools.get(call.name)
                if tool is None:
                    results.append(ToolResultBlock(call.id, f"Unknown tool '{call.name}'", is_error=True))
                    continue
                try:
                    results.append(ToolResultBlock(call.id, tool(call.input)))
                except Exception as exc:  # tools fail; the model should see why
                    results.append(
                        ToolResultBlock(call.id, f"{type(exc).__name__}: {exc}", is_error=True)
                    )
            messages.append(Message("user", list(results)))

        raise AgentFailed(f"{self.name} produced no valid output in {self.max_steps} steps")

    # ------------------------------------------------------------ logging

    def _log_usage(self, model: str, usage: Usage) -> None:
        if self.event_log:
            self.event_log.log_usage(self.name, model, usage.input_tokens, usage.output_tokens)

    def _log_output(self, result: AgentResult) -> None:
        if self.event_log:
            self.event_log.log(
                type="agent_output",
                desk=self.desk,
                agent=self.name,
                payload={
                    "output_type": type(result.output).__name__,
                    "output": result.output.model_dump(mode="json"),
                    "steps": result.steps,
                    "seconds": round(result.seconds, 2),
                },
            )


def _short_errors(exc: ValidationError) -> str:
    lines = [
        f"- {'.'.join(str(p) for p in err['loc']) or 'result'}: {err['msg']}" for err in exc.errors()
    ]
    return "Your result failed validation. Fix these and call submit_result again:\n" + "\n".join(lines)
