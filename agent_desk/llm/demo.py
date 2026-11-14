"""A rule based stand-in LLM for `--dry-run`. No network, no spend.

It recognises which agent is calling from the shape of the `submit_result`
schema and answers with a fixed, valid result built from the numbers in the
task context. The script walks every branch of the pipeline:

- EUR_USD: macro long + technical long   → agree, full size, Structurer levels
- GBP_USD: macro short + technical neutral → macro only, half size, ATR levels
- USD_JPY: macro long + technical short  → conflict, no trade

Nothing it says is a market view.
"""

from __future__ import annotations

import json
from typing import Any

from agent_desk.llm.base import LLMClient, LLMResponse, Message, TextBlock, ToolSpec, ToolUseBlock, Usage

TAG = "[DEMO]"
MACRO = {"EUR_USD": ("long", 0.72), "GBP_USD": ("short", 0.68), "USD_JPY": ("long", 0.62)}
TECHNICAL = {"EUR_USD": "long", "USD_JPY": "short"}
IMPULSE = {"USD": "bearish", "EUR": "bullish", "GBP": "bearish", "JPY": "bearish"}


def _context(messages: list[Message]) -> dict[str, Any]:
    first = next((b.text for b in messages[0].content if isinstance(b, TextBlock)), "")
    _, _, raw = first.partition("\n\nContext:\n")
    try:
        return json.loads(raw) if raw else {}
    except json.JSONDecodeError:
        return {}


def _data_brief(ctx: dict[str, Any]) -> dict[str, Any]:
    rows = ctx.get("released_last_7_days", [])
    ccys = sorted({r["ccy"] for r in rows + ctx.get("scheduled_next_7_days", [])} | set(IMPULSE))
    return {
        "releases": [
            {"event": r["event"], "currency": r["ccy"], "kind": "surprise", "impulse": IMPULSE.get(r["ccy"], "neutral"),
             "note": f"{TAG} scripted read of the release."}
            for r in rows[:5]
        ],
        "impulses": [
            {"currency": c, "impulse": IMPULSE.get(c, "neutral"), "strength": 0.5,
             "rate_expectations": f"{TAG} scripted: no real pricing read.", "summary": f"{TAG} scripted impulse for {c}."}
            for c in ccys
        ],
        "upcoming_risk_events": [f"{r['when']} {r['ccy']} {r['event']}" for r in ctx.get("scheduled_next_7_days", [])[:5]],
        "summary": f"{TAG} Scripted data brief from the dry run LLM. Not an analysis.",
    }


def _macro(ctx: dict[str, Any]) -> dict[str, Any]:
    views = []
    for pair in ctx.get("price_context", {}):
        bias, conv = MACRO.get(pair, ("neutral", 0.3))
        views.append({
            "instrument": pair, "bias": bias, "conviction": conv,
            "thesis": f"{TAG} Scripted {bias} view on {pair} so the dry run exercises the pipeline.",
            "catalysts": [f"{TAG} none"], "invalidation": f"{TAG} not applicable",
        })
    return {"views": views}


def _technical(ctx: dict[str, Any]) -> dict[str, Any]:
    feats, quote = ctx.get("features", {}), ctx.get("quote", {})
    bias = TECHNICAL.get(feats.get("instrument", ""), "neutral")
    atr = (feats.get("D") or {}).get("atr")
    if bias == "neutral" or not atr:
        return {"bias": "neutral", "setup": "none", "conviction": 0.3, "reasoning": f"{TAG} Scripted: no setup."}
    sign = 1 if bias == "long" else -1
    mid = quote["mid"]
    lo, hi = sorted((mid - 0.15 * atr, mid + 0.15 * atr))
    return {
        "bias": bias, "setup": f"{TAG} scripted setup", "conviction": 0.66,
        "entry_low": lo, "entry_high": hi,
        "stop": mid - sign * 1.2 * atr, "target": mid + sign * 2.6 * atr,
        "valid_until": "next cycle", "reasoning": f"{TAG} Scripted {bias} view with levels 1.2 and 2.6 ATR from price.",
    }


def _critique(ctx: dict[str, Any]) -> dict[str, Any]:
    return {"counter_arguments": [f"{TAG} Scripted objection: the move may already be priced."],
            "conviction_penalty": 0.05, "verdict": "proceed"}


def _structure(ctx: dict[str, Any]) -> dict[str, Any]:
    tech, quote = ctx["technical_view"], ctx["live_quote"]
    return {"action": "enter_now", "entry": quote["ask"] if ctx["direction"] == "long" else quote["bid"],
            "stop": tech["stop"], "target": tech["target"], "rationale": f"{TAG} Scripted: technical levels used as given."}


def _review(ctx: dict[str, Any]) -> dict[str, Any]:
    if ctx.get("book", {}).get("positions"):
        return {"decision": "reduce", "size_multiplier": 0.75,
                "reasons": [f"{TAG} Scripted: the book already holds a position, trimming the new one."]}
    return {"decision": "approve", "size_multiplier": 1.0, "reasons": [f"{TAG} Scripted approval."]}


# The field that only one agent's output schema has → how to answer it.
HANDLERS = {
    "impulses": _data_brief,
    "views": _macro,
    "setup": _technical,
    "counter_arguments": _critique,
    "action": _structure,
    "decision": _review,
}


class DemoLLM(LLMClient):
    def __init__(self) -> None:
        self.calls = 0

    def complete(self, *, model: str, system: str, messages: list[Message], tools: list[ToolSpec], max_tokens: int) -> LLMResponse:
        self.calls += 1
        submit = next((t for t in tools if t.name == "submit_result"), None)
        if submit is None:
            return LLMResponse([TextBlock("OK")], "end_turn", "demo", Usage(0, 0))
        props = submit.input_schema.get("properties", {})
        for field, handler in HANDLERS.items():
            if field in props:
                payload = handler(_context(messages))
                return LLMResponse([ToolUseBlock(f"demo_{self.calls}", "submit_result", payload)], "tool_use", "demo", Usage(0, 0))
        raise RuntimeError(f"DemoLLM has no script for an output with fields {sorted(props)}")
