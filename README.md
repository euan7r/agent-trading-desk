# agent-trading-desk

A multi-agent trading firm modelled on a sales and trading desk. Research, structuring, risk and execution agents produce, challenge and size FX trade ideas, which are paper traded against live OANDA prices and tracked against benchmarks.

> Status: session 1, core engine. Agents and the dashboard come next.

## How it fits together

```
 Research agents ──TradeIdea──▶ Structuring agent ──TradeProposal──▶ Risk engine (hard limits in code)
                                                                         │ RiskVerdict
                                                                         ▼
 Dashboard ◀── SQLite event log ◀──── Fill / ClosedTrade ◀──── Paper broker (live OANDA quotes)
```

| Module | Role |
|---|---|
| `agent_desk/schemas.py` | Typed messages every agent speaks: `TradeIdea`, `TradeProposal`, `RiskVerdict`, `Order`, `Fill`, `Position` |
| `agent_desk/llm/` | Provider-neutral `LLMClient`; Anthropic implementation; `FakeLLM` for free offline tests |
| `agent_desk/agents/base.py` | Agent loop: role prompt, tool calls, validated output via `submit_result`, self-repair on invalid output |
| `agent_desk/risk.py` | Eleven hard checks: daily loss kill switch, risk per trade, leverage, position count, payoff, stale levels |
| `agent_desk/broker.py` | Netting paper broker: bid/ask fills, slippage, stops and targets, P&L in account currency |
| `agent_desk/market.py` | OANDA v20 client and the market data tools agents can call |
| `agent_desk/storage.py` | SQLite event log of every decision, LLM call, fill and equity snapshot |

## Design principles

- **LLMs reason, code enforces.** Agents can argue for or against a trade; only deterministic code sizes it, limits it and executes it.
- **Typed boundaries.** Every message between desks is a validated Pydantic model.
- **Model agnostic.** Any agent can switch model or provider with one line of config.
- **Everything logged.** Each trade can be traced back to the idea, the agent and the reasoning behind it.

## Setup

1. Clone the repo and open the folder in VS Code.
2. Create a virtual environment and install dependencies:
   ```
   python -m venv .venv
   .venv\Scripts\activate
   pip install -r requirements.txt
   ```
3. Copy `.env.example`, rename the copy to `.env`, and fill in your keys. `.env` is ignored by git.
4. Find your OANDA practice account ID if you don't have it:
   ```
   python scripts/get_oanda_account.py
   ```
5. Check everything connects:
   ```
   python scripts/check_connections.py
   ```
6. Run the tests:
   ```
   python -m pytest
   ```

Tunable limits (risk per trade, leverage, daily loss limit, models) are in `config/settings.toml`.
