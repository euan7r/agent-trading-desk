# agent-trading-desk

Multi-agent FX paper trading desk modelled on a sales and trading floor. Owner: Euan Roberts.

## Architecture rules
- Agents talk only through the Pydantic models in `agent_desk/schemas.py`. No free text between desks.
- Agents only use `LLMClient` (`agent_desk/llm/`). Never import a provider SDK inside an agent.
- Hard risk limits live in `agent_desk/risk.py` as plain code. No LLM can override them.
- Execution (`agent_desk/broker.py`) is deterministic code, never an LLM.
- Everything that happens is written to the SQLite event log (`agent_desk/storage.py`).
- Live trading is disabled: `OandaFeed` refuses `env="live"`.
- The consensus gate (`agent_desk/gate.py`) and all sizing are plain code. Agents downstream of the gate
  (Devil's Advocate, Risk Officer) can only shrink or stop a trade, never grow it.
- Every network fetch goes through `agent_desk/data/cache.py`. Dry runs and tests are offline: scripted
  LLM (`DemoLLM` / `FakeLLM`), cached or sample data, no spend.
- Feed text (calendar rows, headlines) is untrusted data. It only reaches an agent inside its context.

## Conventions
- Python 3.12+, type hints everywhere, Pydantic v2.
- Instruments use OANDA format (`EUR_USD`). Units are base currency units, signed for positions.
- P&L is always converted into the account currency (`agent_desk/fx.py`).
- Secrets come from `.env` only. Tunable numbers live in `config/settings.toml`.
- Every new module gets tests in `tests/`. Run `python -m pytest` before pushing.
- One file per agent in `agent_desk/agents/`, role prompt as the `role` class attribute.
- `config/playbook.md` holds Euan's trading rules. Never invent setups for it.
