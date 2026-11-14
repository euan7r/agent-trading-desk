# agent-trading-desk

A multi-agent trading firm modelled on a sales and trading desk. Research, structuring, risk and execution agents produce, challenge and size FX trade ideas, which are paper traded against live OANDA prices and tracked against benchmarks.

> Status: session 2, first FX desk. One full research → trade cycle runs end to end on paper. The dashboard and the daily scheduler come next.

## One cycle

```
python -m agent_desk.run --once --dry-run     # offline: scripted LLM, cached or sample data, no spend
python -m agent_desk.run --once               # real: OANDA practice quotes, live calendar and news, real LLM calls
python -m agent_desk.run --once --pairs EUR_USD,GBP_USD
```

Each cycle prints a report (data read, views, gate decisions, risk verdicts, trades, cost) and logs everything to SQLite.

```
 quotes ─▶ check stops/targets ─▶ News & Data Analyst ─▶ Macro Analyst ──┐
           (calendar: actual vs consensus vs previous, headlines)        ├─▶ consensus gate (code)
                         code computed features ─▶ Technical Agent ──────┘        │
                                                                                  ▼
 paper broker ◀─ Risk Officer ◀─ risk engine (code) ◀─ sizing (code) ◀─ Structurer ◀─ Devil's Advocate
```

**Consensus gate**

| Macro | Technical | Result |
|---|---|---|
| view | same view | trade, full size |
| view | neutral | trade, half size, stop and target from ATR rules |
| neutral | view | no trade, logged |
| view | opposite view | no trade, logged as a conflict |

**Agents**

| Agent | Model tier | Reads | Writes |
|---|---|---|---|
| News & Data Analyst | default | Calendar (last and next 7 days), headlines | `DataBrief`: per release read, per currency impulse, rate expectations nuance |
| Macro Analyst | default | `DataBrief`, daily and 4 hour price context | `MacroView` per pair, in one call |
| Technical / Discretionary | default | Code computed features + `config/playbook.md` | `TechnicalView`: bias, setup, entry zone, stop, target |
| Devil's Advocate | default | The idea and both views | `Critique`: conviction penalty (0 to 0.3), proceed / reduce / kill |
| Structurer | fast | Views, critique, live quote, ATR | `StructureDecision`: enter now or wait, stop, target |
| Risk Officer | default | Proposal, engine verdict, book, currency exposure, events in 24h | `RiskReview`: approve / reduce / reject |

The Technical agent only trades the setups written in `config/playbook.md` (daily pin bar rejection, fakeout, trend continuation) and must tag its view with one of them from the `Setup` enum. With no clean setup it answers neutral, and the desk can then only take a half size macro trade.

**Data sources** (both free, no key)
- Economic calendar: Nasdaq's public economic calendar endpoint, which carries actual, consensus and previous. It is unofficial, so it sits behind a `CalendarProvider` interface in `agent_desk/data/calendar.py`.
- News: RSS from the Federal Reserve, ECB, Bank of England and Bank of Japan, plus FXStreet. Feeds are listed in `config/settings.toml`.

Check both from your machine (free, no LLM calls): `python scripts/check_data_feeds.py`

**Safety rails**
- Quotes older than `max_quote_age_minutes` mean the market is closed: research runs, nothing is executed.
- A per cycle token budget stops new LLM calls once spent. Each report ends with tokens and estimated cost.
- One agent failing skips that pair. The cycle always completes and the book is saved after every fill.
- A pair with an open position is left to its stop and target; no new idea is run on it.

## Setup attribution

Every trade is tagged with the strategy it came from, so performance can be measured per setup.

- `Setup` is an enum: `pin_bar_rejection`, `fakeout`, `trend_continuation`, `macro_only`, `none`. The Technical agent picks one; free text fails validation and is sent back. Trades the gate lets through on macro alone are tagged `macro_only` by code.
- The tag rides from `TechnicalView` through `TradeProposal`, `Order` and `Position` to `ClosedTrade`, with the gate path (`agree` or `macro_only`), the final conviction, and whether the Devil's Advocate or the Risk Officer cut the size.
- Initial risk is the distance from the fill to the stop in account currency, fixed by the broker at the fill. Each closed trade stores its R multiple: P&L / initial risk.
- Every technical view is logged to the `technical_views` table with where its pair ended up, including setups that never traded. A neutral view can still name a setup that a "do not trade" rule blocked.

```
python scripts/setup_report.py              # the real book
python scripts/setup_report.py --dry-run    # the dry run database
```

Per setup it prints the number of trades, win rate, average R, expectancy (account currency per trade), total P&L and average holding time, then how often each setup appeared and where it was filtered out. Thresholds for the code computed flags (pin bar wick ratio, EMA flat and tangled) are in `[features]` in `config/settings.toml`.

## Modules

| Module | Role |
|---|---|
| `agent_desk/schemas.py` | Typed messages every agent speaks |
| `agent_desk/llm/` | Provider-neutral `LLMClient`; Anthropic implementation; `FakeLLM` and `DemoLLM` for free offline runs; token budget |
| `agent_desk/agents/` | Agent loop (`base.py`) and one file per agent |
| `agent_desk/features.py` | Deterministic technical features: swing structure, key levels, ATR, EMAs (slope, flat, tangled), distance from the 20 EMA in ATRs, pin bars, inside days and candle overlap, sessions |
| `agent_desk/attribution.py` | Per setup performance and view counts, read from the event log |
| `agent_desk/data/` | Calendar, news and market data, all through a SQLite cache |
| `agent_desk/gate.py` | The agreement rule and size multiplier |
| `agent_desk/orchestrator.py` | Runs the cycle: budget guard, error isolation, sizing |
| `agent_desk/risk.py` | Eleven hard checks: daily loss kill switch, risk per trade, leverage, position count, payoff, stale levels |
| `agent_desk/broker.py` | Netting paper broker: bid/ask fills, slippage, stops and targets, P&L in account currency |
| `agent_desk/state.py` | Persists the book so restarts lose nothing |
| `agent_desk/storage.py` | SQLite event log, data cache, raw inputs per cycle |
| `agent_desk/run.py`, `agent_desk/report.py` | CLI and the cycle report |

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
7. Check the data feeds, then run a cycle offline before a real one:
   ```
   python scripts/check_data_feeds.py
   python -m agent_desk.run --once --dry-run
   python -m agent_desk.run --once
   ```

Tunable numbers (risk limits, gate multipliers, ATR rules, schedule, token budget, model per agent, feeds) are in `config/settings.toml`.
