"""Tools: Python functions an agent is allowed to call.

Each tool declares its arguments as a Pydantic model, so the JSON schema the
LLM sees and the validation of what it sends back come from the same place.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel

from agent_desk.llm.base import ToolSpec


def inline_schema(model: type[BaseModel], drop: set[str] | None = None) -> dict[str, Any]:
    """JSON schema with $refs resolved inline. Plainer schemas work better across providers."""
    schema = model.model_json_schema()
    defs = schema.pop("$defs", {})

    def resolve(node: Any) -> Any:
        if isinstance(node, dict):
            if "$ref" in node:
                ref = node["$ref"].split("/")[-1]
                merged = {**resolve(defs[ref]), **{k: v for k, v in node.items() if k != "$ref"}}
                return merged
            return {k: resolve(v) for k, v in node.items()}
        if isinstance(node, list):
            return [resolve(v) for v in node]
        return node

    schema = resolve(schema)
    schema.pop("title", None)
    for key in drop or set():
        schema.get("properties", {}).pop(key, None)
        if key in schema.get("required", []):
            schema["required"].remove(key)
    return schema


class NoArgs(BaseModel):
    pass


@dataclass
class Tool:
    name: str
    description: str
    fn: Callable[[Any], Any]
    args_model: type[BaseModel] = NoArgs

    def spec(self) -> ToolSpec:
        return ToolSpec(self.name, self.description, inline_schema(self.args_model))

    def __call__(self, raw_args: dict[str, Any]) -> str:
        args = self.args_model.model_validate(raw_args)
        result = self.fn(args)
        return to_text(result)


def to_text(value: Any) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, BaseModel):
        return value.model_dump_json()
    if isinstance(value, list) and value and isinstance(value[0], BaseModel):
        return json.dumps([v.model_dump(mode="json") for v in value])
    return json.dumps(value, default=str)
