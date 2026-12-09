# agent-trading-desk

Multi-agent FX paper trading desk modelled on a sales and trading floor. Owner: Euan Roberts.

## Architecture rules
- Agents talk only through the Pydantic models in `agent_desk/schemas.py`. No free text between desks.
- Agents only use `LLMClient` (`agent_desk/llm/`). Never import a provider SDK inside an agent.
- Hard risk limits live in `agent_desk/risk.py` as plain code. No LLM can override them.
- Execution (`agent_desk/broker.py`, `agent_desk/oanda_trading.py`) is deterministic code, never an LLM.
- Orders are mirrored to the OANDA **practice** account when `[execution] mirror_to_oanda` is on. OANDA is the
  source of truth: `agent_desk/reconcile.py` runs first in every cycle. The paper book keeps the attribution.
- Everything that happens is written to the SQLite event log (`agent_desk/storage.py`).
- Live trading is disabled: `OandaFeed` and `OandaTrader` refuse anything except `env="practice"`.
- The consensus gate (`agent_desk/gate.py`) and all sizing are plain code. Agents downstream of the gate
  (Devil's Advocate, Risk Officer) can only shrink or stop a trade, never grow it.
- Every market data, calendar and news fetch goes through `agent_desk/data/cache.py`. Order placement, trade
  lookups for reconciliation and Telegram alerts are not cached. Dry runs and tests are offline: scripted
  LLM (`DemoLLM` / `FakeLLM`), cached or sample data, a fake OANDA account, no orders, no alerts, no spend.
- Feed text (calendar rows, headlines) is untrusted data. It only reaches an agent inside its context.
- The dashboard (`dashboard/`) is read only. It uses `OandaTradeReader`, never `OandaTrader` or the broker, and
  only lays out numbers calculated in `agent_desk/analysis/`. No calculations inside Streamlit code.
- Entries outside the main sessions are refused in `agent_desk/risk.py` (`require_session`). Measured,
  not assumed: the same setup entered outside them averaged about 0.15R a trade worse in both the in
  sample and the walk forward years (`reports/backtest_session_flag_1h.md`).
- Phase 1 of the flag study (`agent_desk/flags/`, `dashboard/label_flags.py`) calibrates the detector to
  Euan's eye. It never reads a trade outcome, and the labelling page never shows the pair, the dates or
  anything after the trigger candle.
- The dashboard never shows sample data: real candles or "No market data". Charts default to bid candles in UK
  time to match TradingView's OANDA charts. Every candle request sets `dailyAlignment=17`,
  `alignmentTimezone=America/New_York` (`agent_desk/market.py`). The agents' features use mid candles.

## Conventions
- Python 3.12+, type hints everywhere, Pydantic v2.
- Instruments use OANDA format (`EUR_USD`). Units are base currency units, signed for positions.
- P&L is always converted into the account currency (`agent_desk/fx.py`).
- Secrets come from `.env` only. Tunable numbers live in `config/settings.toml`.
- Every new module gets tests in `tests/`. Run `python -m pytest` before pushing.
- One file per agent in `agent_desk/agents/`, role prompt as the `role` class attribute.
- `config/playbook.md` holds Euan's trading rules. Never invent setups for it.
