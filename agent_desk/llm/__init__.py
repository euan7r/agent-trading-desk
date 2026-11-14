from agent_desk.llm.base import (
    LLMClient,
    LLMResponse,
    Message,
    TextBlock,
    ToolResultBlock,
    ToolSpec,
    ToolUseBlock,
    Usage,
)

__all__ = [
    "LLMClient",
    "LLMResponse",
    "Message",
    "TextBlock",
    "ToolResultBlock",
    "ToolSpec",
    "ToolUseBlock",
    "Usage",
    "make_client",
]


def make_client(settings) -> LLMClient:
    """Build the configured provider's client."""
    provider = settings.llm.provider
    if provider == "anthropic":
        from agent_desk.llm.anthropic_client import AnthropicClient

        return AnthropicClient(settings.secrets.anthropic_api_key)
    raise ValueError(f"Unknown LLM provider '{provider}'")
