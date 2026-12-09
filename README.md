# agent-trading-desk

A multi-agent trading firm modelled on a sales and trading desk. Research, structuring, risk and execution agents produce, challenge and size FX trade ideas, which are paper traded against live OANDA prices and tracked against benchmarks.

> Status: session 3a. The desk runs a full research → trade cycle, mirrors its orders to the OANDA **practice** account, reconciles against it every cycle, alerts by Telegram and can be scheduled for 13:00 UK on weekdays. Live trading is refused in code. A read only dashboard shows charts, the reasoning behind every trade, performance against benchmarks, flags and costs.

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
 execution ◀─ Risk Officer ◀─ risk engine (code) ◀─ sizing (code) ◀─ Structurer ◀─ Devil's Advocate
 (desk book + OANDA practice)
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
- No stop wider than 1.5 x daily ATR (`max_stop_atr`): a hard check in the risk engine, as the playbook says.
- Orders only ever go to the OANDA practice host. `OandaFeed` and `OandaTrader` refuse any other environment.

## Execution on OANDA practice

With `mirror_to_oanda = true` under `[execution]` in `config/settings.toml`, every order the desk executes is also placed on the OANDA practice account as a market order with `stopLossOnFill` and `takeProfitOnFill`. The desk books OANDA's fill price and stores the OANDA trade ID on the position. The desk's own book still holds what each trade was for (setup, gate path, conviction, initial risk).

- **OANDA unavailable** (timeout, 5xx): the order is filled by the paper broker instead and a `mirror_fallback` flag is logged.
- **OANDA refuses the order** (margin, market halted, stop on the wrong side): nothing is booked, and an `oanda_rejected` flag is logged.
- **Reconciliation** runs at the start of every cycle. It fetches open and recently closed trades; OANDA is the source of truth. A trade OANDA closed at its stop or target is written to `closed_trades` at OANDA's price and realised P&L, with setup, gate path and R multiple intact. Stops or targets changed on OANDA are copied into the book. Every mismatch (units, levels, a trade only one side knows about) is logged as a `flag` event and printed under FLAGS in the cycle report.
- Dry runs and tests never touch OANDA: tests use a fake account.

## Alerts (Telegram, optional)

Alerts are sent for a new trade, a closed trade with its R multiple, a cycle error, the kill switch, and a summary of each cycle. They are off when either key is missing, and a failed alert never stops a cycle.

1. In Telegram, open a chat with **@BotFather**, send `/newbot`, and choose a name and a username ending in `bot`. BotFather replies with a token.
2. Put the token in `.env` as `TELEGRAM_BOT_TOKEN`.
3. Open your new bot in Telegram and press **Start**.
4. Run `python scripts/check_telegram.py`. It prints your chat id; put it in `.env` as `TELEGRAM_CHAT_ID`.
5. Run `python scripts/check_telegram.py` again. It sends a test message.

## Daily schedule (Windows)

```
powershell -ExecutionPolicy Bypass -File scripts\install_schedule.ps1
```

This creates a Task Scheduler job, `AgentTradingDesk-Cycle`, that runs one cycle at 13:00 on weekdays using `.venv`, with "run as soon as possible after a missed start" switched on. Output goes to `data/logs/cycle_<date>_<time>.log`. The task uses the PC's local time, which must be UK time, and runs only while you are logged on. Add `-Remove` to delete it, or `-Time 12:30` to change the time.

## Dashboard

```
streamlit run dashboard/app.py                  # the real book and the OANDA practice account
streamlit run dashboard/app.py -- --dry-run     # the dry run database, offline (run a dry cycle first)
```

It opens at http://localhost:8501. The dashboard is **read only**: it never places, edits or closes an order. The only OANDA client it uses, `OandaTradeReader`, has no method that sends one, and a test checks the dashboard code never references the order client or the broker.

| Page | What it shows |
|---|---|
| Charts | TradingView Lightweight Charts from real OANDA candles (never sample data), with pair, timeframe (M15, H1, H4, D) and price (bid, mid, ask) selectors. Bid by default and UK time, to match TradingView's OANDA charts. Each open trade's entry, stop and target as price lines; entry and exit markers coloured by setup. Toggle the overlays the agents see: EMA 20/50/200, previous day high and low, swing levels, pin bars. |
| Trades and reasoning | Open and closed trades. Click one for its full chain: news brief, macro view, technical view and setup, gate path, devil's advocate critique, every risk engine check, risk officer verdict, size cuts and R multiple. |
| Performance | Equity against the S&P 500 (OANDA `SPX500_USD` daily), cash at SONIA (Bank of England `IUDSOIA`), a simple trend following baseline on the same pairs with the same risk per trade, and the S&P 500 scaled to the desk's volatility. Sharpe, maximum drawdown, correlation to the S&P. Breakdowns by setup, gate path and pair; R multiple distribution. |
| Activity and flags | Latest cycles, reconciliation flags, errors, conflicts and filtered setups. |
| Costs | Tokens and estimated spend per agent and per cycle. |

How it works:
- The chart is drawn once and polls a small JSON endpoint on `127.0.0.1` every 5 seconds, updating in place, so zoom and scroll are never reset. The endpoint answers GET only.
- Every calculation lives in `agent_desk/analysis/` as plain tested Python. `dashboard/app.py` only lays the results out.
- OANDA and benchmark fetches go through the SQLite cache (a few seconds for live candles, 30 minutes for daily candles, 12 hours for SONIA).
- The dashboard never shows synthetic sample data. In dry run mode nothing touches the network: real candles cached by an earlier live session are replayed, and anything never cached shows "No market data" (charts) or is left out (benchmark lines). Sample data is only used by the offline trading cycle and the tests.
- Every candle request, from the dashboard and the trading cycle, sets `dailyAlignment=17` and `alignmentTimezone=America/New_York`: daily candles are cut at 17:00 New York (22:00 UK in winter) and 4 hour candles line up with that. A daily candle is labelled with its trading day, as on TradingView: the candle that opens Sunday 22:00 UK is Monday's.
- The chart's overlays (EMAs, swing levels, pin bars) are calculated from the candles shown, so on bid they differ by about half the spread from the Technical agent's own numbers, which use mid candles.

### Checking the chart against TradingView

```
python scripts/verify_chart_data.py             # bid; add --price M or --price A for mid or ask
```

For EUR_USD, GBP_USD and USD_JPY it prints the last 5 daily, 4 hour and 1 hour bid candles in UK time, then rebuilds every 4 hour candle from the 1 hour candles inside it and every daily candle from its 4 hour candles and reports any difference. Compare the printed rows with TradingView's `OANDA:EURUSD`, `OANDA:GBPUSD` and `OANDA:USDJPY` charts with the chart time zone set to London.
- The chart library is loaded from unpkg.com, so the Charts page needs internet access even in dry run mode.

### Screenshots

The chart is live OANDA practice data (bid). The other pages were taken from the dry run database, so every view on them is scripted.

| | |
|---|---|
| ![Charts](docs/screenshots/charts.jpg) | ![Trades and reasoning](docs/screenshots/trades.jpg) |
| ![Performance](docs/screenshots/performance.jpg) | ![Activity and flags](docs/screenshots/activity.jpg) |
| ![Costs](docs/screenshots/costs.jpg) | |

## Backtest (stage A)

An honest backtest of the three playbook setups as mechanical rules. Pure code, no LLM, no orders.

```
python -m agent_desk.backtest download              # ten years of OANDA practice D, H4 and H1 bid/ask candles (resumable)
python -m agent_desk.backtest run                   # in sample 2014 to 2020 and walk forward 2021 to 2023
python -m agent_desk.backtest run --grids           # plus sensitivity grids and a Monte Carlo drawdown distribution
python -m agent_desk.backtest run --use-holdout     # opens the sealed 2024+ holdout; every use is logged
```

The report is written to `reports/backtest_stage_a.md`.

- **Data** (`agent_desk/backtest/data.py`): candles are fetched in chunks under OANDA's 5000 limit, with `dailyAlignment=17`, `alignmentTimezone=America/New_York`, and stored through the cache layer in `data/history.db` (gitignored). Finished periods never expire, so a stopped download resumes where it left off.
- **Rules** (`rules.py`): `pin_bar_rejection`, `fakeout` and `trend_continuation` as the strictest literal reading of `config/playbook.md`, plus the "do not trade" filters (daily chop, extended from the 20 EMA, stop wider than 1.5 x ATR, Asia only hours, Friday after 16:00 UK) and a mechanical conviction score from the conviction guide. Decisions use completed bars only.
- **Engine** (`engine.py`): the same `features.py`, `size_for_risk`, `conviction_scale` and `RiskEngine` the live desk uses, with a parity test. Entry at the next London or New York 4 hour open, ask for longs and bid for shorts plus slippage; stop and target resolved on 1 hour bars, stop first when both are hit in one bar. The consensus gate is assumed to agree, so this measures the technical rules alone.
- **No lookahead**: a test changes every bar after a cut and checks that no signal before the cut moves.
- **Evaluation** (`evaluate.py`): fixed periods, by setup, pair and year, against a random entry baseline with the same stops, targets and sizing. The 2024+ holdout only runs with `--use-holdout` and appends to `reports/holdout_uses.log` and the event log.

## Pin bar study (v2)

A separate, simpler study on the same engine: is a daily pin bar worth anything on its own? Stage A read the playbook's pin bar rule literally and it almost never triggered, so this strips the idea back.

```
python -m agent_desk.backtest pin        # writes reports/backtest_pin_v2.md
```

The pin: a daily candle (17:00 New York close) whose wick is at least 2/3 of its range with the close in the opposite third. Entry at the next London 4 hour open, stop beyond the wick extreme by the spread, target a fixed R multiple of the realised risk. Costs, sizing and the hard risk checks come from the engine, which is the live desk's own code.

Four variants, fixed before the numbers were seen and all reported:

| | Filter |
|---|---|
| A | any pin (baseline) |
| B | the wick swept the previous day's extreme and the candle closed back inside its range |
| C | the pin points the same way as the daily EMA 50 slope |
| D | the wick reached a confirmed daily swing level from the last 60 days |

Each runs at 3R, 4R and 5R, with and without a 20 trading day maximum hold: 24 configurations per period. **4R with no time stop is the primary result**; the rest are sensitivity checks, not a menu to pick a winner from. Periods are in sample 2014 to 2020 and walk forward 2021 to 2023. The 2024 onwards holdout is not touched by this study.

Every result carries the standard error of its average R, a t statistic and a 10,000 sample percentile bootstrap interval, alongside the win rate it would need just to break even after costs. An interval that includes zero is labelled **not distinguishable from noise**, which is the honest answer for most of these results.

## Flag study, phase 1: calibration

Before any flag rule is backtested, the detector is taught what Euan actually means by a flag.
Phase 1 produces the answers; it never looks at a trade outcome.

```
python scripts/find_flag_candidates.py          # writes data/labels/candidates.json
python scripts/find_flag_candidates.py --bulls  # batch two: every bull the first batch missed
streamlit run dashboard/label_flags.py          # label them by eye, http://localhost:8501
```

The page reads every `data/labels/candidates*.json` as one set, first batch first, and resumes at the
first unanswered one, so a new batch is just another file.

```
streamlit run dashboard/label_levels.py         # point at the level, on every chart you ticked one
```

Phase 1 found that the level break is what Euan is judging and that the detector cannot tell his
levels from any other pivot, so this page asks him directly: the same blind chart, and a click on the
candle that makes the level. The pick is stored as a bar and an anchor, not just a price
(`data/labels/level_picks.csv`), so age, prior reactions and whether it is the window's extreme all
become computable. Reactions to the level can be clicked in too.

The finder is deliberately loose: a pole of 3 to 10 four hour bars at least 1.5 ATR tall and
mostly one way, then 3 to 12 bars of consolidation that neither gives back more than 70% of the
pole nor runs more than 25% past it. Over 2014 to 2020 on EUR_USD, GBP_USD and USD_JPY it finds
about 1,200 candidates, of which 200 are sampled evenly across pair, year and direction.

The labelling page is blind on purpose: about 80 four hour bars ending at the trigger candle,
no pair name, no dates, no time axis, and nothing after the trigger. Prices are rescaled so the
window opens at 100, because the price level alone would name the pair. Bear setups are shown
the way they happened, not flipped. **T** takes, **R** rejects, **U** is unsure, **B** goes back;
three tick boxes record whether the pole broke a level, whether there was a retest, and whether
the flag ended on a pin. Every answer is written to `data/labels/flag_labels.csv` the moment it
is given, so closing the tab loses nothing and reopening it carries on where it stopped. Flags
the finder missed can be added by hand; they go to `data/labels/added_flags.csv`.

Both the candidates and the answers are committed, so the labelled set is reproducible without
the gitignored price history.

### Calibration

```
python scripts/flag_calibration.py          # writes reports/flag_calibration.md and its charts
```

The strict detector (`agent_desk/flags/detector.py`) reads a pole, a flag, a swing level the pole
broke, a retest of that level and a pin on the trigger bar, all from completed bars only. Its
thresholds are tuned on the first 70% of the answers by trigger date and scored once on the last
30%. Trade outcomes are not used at any point in phase 1.

**The result, after 703 labelled candidates, 603 of them bulls: the level break is the decision.**
On the 430 bulls answered with the tick boxes in use, Euan took 99% of the ones where he ticked *pole
broke a level* and 5% of the ones where he did not — a correlation of +0.92 with his own answer, far
stronger than anything the 405 threshold combinations found. The shape fit does now beat its noise
bar (+0.16 on the held back years, 64% precision against a 39% base rate), but it takes only 11 of
150 candidates, so it is a tiebreak rather than a rule.

The detector does not yet see the levels he sees: its test fires on 401 of those 430 where he ticks
140, and his are nearly a subset of its own. Eighty one stricter definitions were tried — bigger
pivots, older ones, more prominent ones, ones price had returned to — and the best reaches +0.19.
Teaching it which levels matter is where phase 2 starts.

`reports/flag_calibration.md` has the full numbers and example charts of every match, miss and false
alarm.

### The flag as a setup

```
python -m agent_desk.backtest flag        # writes reports/backtest_flag.md
```

The calibrated detector, traded mechanically on the stage A engine: entry at the next 4H open, stop
below the highest broken level the flag sits over with half a 4H ATR of room, 3R target, 0.5% risk,
real spreads and the hard risk checks. Long only.

**It does not work.** Walk forward 2021 to 2023 it averaged +0.09R over 66 trades, an interval of
-0.34 to +0.51 that includes zero, and random entries with the same stops and targets beat it in 15
of 20 runs. The in sample years are worse and do not count anyway: the thresholds were fitted to
Euan's labels on them. The 2024+ holdout has not been opened.

**And there was nothing to reproduce.** The same report trades every labelled candidate identically
and compares the ones Euan took with the ones he turned down: -0.12R against -0.03R, and his takes
lose at ten of twelve target and stop settings. He labelled blind, so the calls cannot have been
shaped by the outcome, which makes it a fair test. It is also the ceiling on the detector: copying
an eye more faithfully cannot produce an edge the eye did not have. What it does not touch is the
context the blind charts removed — the daily, round numbers, the week's open, the news.

### Seeing what happened next

```
streamlit run dashboard/review_outcomes.py      # the trades behind the numbers, worst first
```

Each chart Euan judged, the trade the eye test simulated on it, and the ten 4 hour candles that
followed, with the entry, stop and target drawn on. Not blind: the pair, the dates and the real
prices are all shown, because the experiment that needed blindness is over and this one is about
seeing what the blindness hid. His verdict on each — still right, bad read, missing context, stop
too tight — goes to `data/labels/review_notes.csv`. Those verdicts are evidence about the
experiment; nothing feeds back into the detector's thresholds.

### Break and reclaim

```
python -m agent_desk.backtest reclaim      # writes reports/backtest_reclaim.md
```

The setup Euan says he actually trades, specified in `config/setup_break_and_reclaim.md` and
committed before any data for it was looked at: a 4H close through a swing high, a hold, a pin
sweeping back through the level and rejecting it, and a reclaim of the post-break high. Entry on the
reclaim, stop at the manipulation day's low, 3R, 0.5% fixed, 28 pairs. Nothing in it is fitted.

**It loses, and this time the losing is significant.** Walk forward 2021 to 2023: 286 trades,
-0.23R, 19% win rate against a 25% breakeven, profit factor 0.70, maximum drawdown -30%, interval
-0.42 to -0.05. It beat random entries in 0 of 20 runs. Every pre-registered variant lands in the
same place. The 2024+ holdout is still sealed.

### Session filters

```
python -m agent_desk.backtest session            # 4 hour bars
python -m agent_desk.backtest session --hourly   # the same thing on hourly bars
```

The flag again, but gated on the session the trigger bar falls in, specified in
`config/setup_ny_session_flag.md` before the data was looked at. A 4H close above the previous
session's high, a flag, and the trigger inside New York. Stop below that session's low, 3R, 28 pairs.

**Sixteen cells, none significant.** New York, the named hypothesis, gave +0.04R walk forward against
the no-session control's -0.05R, and -0.22R in sample against -0.17R. London beat New York in both
periods. Every session is positive walk forward and negative in sample, control included, which says
the periods differ and the sessions do not.

On hourly bars, where a bar falls cleanly inside one session and Asia can be studied properly, New
York is +0.09R in sample and -0.17R walk forward and loses to random entries in 15 of 20 runs. The
one consistent effect is that **any** session filter beats no filter by about +0.15R in both periods
— the control is the worst cell in the study. That is worth having as a rule (do not enter in dead
hours, where spreads are wide and fills are poor) and it is not an edge: it takes a losing setup to
a less losing one.

`--rebuild` rewrites either report from the saved backtests in seconds instead of re-running them.

That finding is now a hard check: `risk.py` refuses an entry when no allowed session is open
(`require_session`, `allowed_sessions` in `config/settings.toml`). It is the only rule in the desk
that came out of a backtest rather than out of the playbook.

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
| `agent_desk/risk.py` | Twelve hard checks: daily loss kill switch, risk per trade, leverage, position count, payoff, stale levels, maximum stop in ATRs |
| `agent_desk/broker.py` | The desk's book: netting paper broker with bid/ask fills, slippage, stops and targets, P&L in account currency; books OANDA fills and closes when mirroring is on |
| `agent_desk/oanda_trading.py` | Market orders and trade lookups on the OANDA practice account |
| `agent_desk/reconcile.py` | Start of cycle reconciliation against OANDA, with mismatch flags |
| `agent_desk/alerts.py` | Telegram alerts |
| `agent_desk/state.py` | Persists the book so restarts lose nothing |
| `agent_desk/storage.py` | SQLite event log, data cache, raw inputs per cycle |
| `agent_desk/run.py`, `agent_desk/report.py` | CLI and the cycle report |
| `agent_desk/backtest/pin_rules.py` | The simple pin bar and its four pre-registered variant filters |
| `agent_desk/backtest/significance.py` | Standard error, t statistic, bootstrap intervals, breakeven win rate |
| `agent_desk/flags/candidates.py` | The loose 4H flag finder and the stratified sample to label |
| `agent_desk/flags/detector.py` | The strict detector: pole, flag, level break, retest, pin |
| `agent_desk/flags/tune.py` | Fitting its thresholds to the answers, and what the search is worth |
| `agent_desk/flags/labels.py` | Euan's answers: written at once, resumable, plus the flags he adds |
| `agent_desk/analysis/` | Everything the dashboard calculates: performance and benchmarks, trade reasoning chains, activity, costs, chart data, cached data sources, the chart's local JSON endpoint |
| `dashboard/` | The Streamlit app, the chart page and the flag labelling page (layout only) |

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
