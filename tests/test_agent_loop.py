import pytest
from pydantic import BaseModel

from agent_desk.agents import Agent, AgentFailed
from agent_desk.llm.base import LLMResponse, TextBlock, ToolResultBlock, ToolUseBlock, Usage
from agent_desk.llm.fake import FakeLLM
from agent_desk.schemas import TradeIdea
from agent_desk.storage import EventLog
from agent_desk.tools import Tool


class EchoArgs(BaseModel):
    instrument: str


def price_tool():
    return Tool("get_price", "Price for an instrument", lambda a: {"instrument": a.instrument, "mid": 1.08}, EchoArgs)


class IdeaAgent(Agent[TradeIdea]):
    name = "test_macro"
    role = "You are a test macro analyst."
    output_model = TradeIdea

    def output_defaults(self):
        return {"author": self.name}


def reply(*blocks, stop="tool_use"):
    return LLMResponse(content=list(blocks), stop_reason=stop, model="fake", usage=Usage(100, 20))


VALID_IDEA = {
    "instrument": "EUR_USD",
    "direction": "long",
    "thesis": "Rate differentials are narrowing in favour of the euro.",
    "invalidation": "Daily close below 1.0750",
    "conviction": 0.65,
}


def test_tool_call_then_submit():
    llm = FakeLLM([
        reply(ToolUseBlock("t1", "get_price", {"instrument": "EUR_USD"})),
        reply(ToolUseBlock("t2", "submit_result", VALID_IDEA)),
    ])
    log = EventLog(":memory:")
    result = IdeaAgent(llm, "fake", tools=[price_tool()], event_log=log).run("Assess EUR/USD")

    assert result.output.author == "test_macro"  # filled by code, not the model
    assert result.steps == 2
    assert result.usage.input_tokens == 200
    # the tool result was fed back to the model
    second_call_msgs = llm.calls[1]["messages"]
    tool_result = second_call_msgs[-1].content[0]
    assert isinstance(tool_result, ToolResultBlock) and "1.08" in tool_result.content
    # submit schema hides fields the code controls
    assert "submit_result" in llm.calls[0]["tools"]
    assert log.recent_events(type="agent_output")[0]["agent"] == "test_macro"
    assert log.usage_by_agent()[0]["calls"] == 2


def test_invalid_output_is_sent_back_for_repair():
    bad = {**VALID_IDEA, "conviction": 1.7}
    llm = FakeLLM([
        reply(ToolUseBlock("t1", "submit_result", bad)),
        reply(ToolUseBlock("t2", "submit_result", VALID_IDEA)),
    ])
    result = IdeaAgent(llm, "fake").run("Assess EUR/USD")
    assert result.output.conviction == 0.65
    error = llm.calls[1]["messages"][-1].content[0]
    assert error.is_error and "conviction" in error.content


def test_tool_errors_reach_the_model():
    def boom(_):
        raise ConnectionError("OANDA down")

    llm = FakeLLM([
        reply(ToolUseBlock("t1", "get_price", {"instrument": "EUR_USD"})),
        reply(ToolUseBlock("t2", "submit_result", VALID_IDEA)),
    ])
    IdeaAgent(llm, "fake", tools=[Tool("get_price", "x", boom, EchoArgs)]).run("go")
    err = llm.calls[1]["messages"][-1].content[0]
    assert err.is_error and "OANDA down" in err.content


def test_gives_up_after_max_steps():
    llm = FakeLLM([reply(TextBlock("thinking..."), stop="end_turn") for _ in range(3)])
    with pytest.raises(AgentFailed):
        IdeaAgent(llm, "fake", max_steps=3).run("go")


def test_submit_schema_has_no_refs_and_hides_auto_fields():
    agent = IdeaAgent(FakeLLM([]), "fake")
    schema = agent._submit_spec().input_schema
    props = schema["properties"]
    assert "$defs" not in schema and "$ref" not in str(schema)
    assert {"id", "created_at", "author"}.isdisjoint(props)
    assert props["direction"]["enum"] == ["long", "short"]
