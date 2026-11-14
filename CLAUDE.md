# agent-trading-desk

Multi-agent FX paper trading desk modelled on a sales and trading floor. Owner: Euan Roberts.

## Architecture rules
- Agents talk only through the Pydantic models in `agent_desk/schemas.py`. No free text between desks.
- Agents only use `LLMClient` (`agent_desk/llm/`). Never import a provider SDK inside an agent.
- Hard risk limits live in `agent_desk/risk.py` as plain code. No LLM can override them.
- Execution (`agent_desk/broker.py`) is deterministic code, never an LLM.
- Everything that happens is written to the SQLite event log (`agent_desk/storage.py`).
- Live trading is disabled: `OandaFeed` refuses `env="live"`.

## Conventions
- Python 3.12+, type hints everywhere, Pydantic v2.
- Instruments use OANDA format (`EUR_USD`). Units are base currency units, signed for positions.
- P&L is always converted into the account currency (`agent_desk/fx.py`).
- Secrets come from `.env` only. Tunable numbers live in `config/settings.toml`.
- Every new module gets tests in `tests/`. Run `python -m pytest` before pushing.
