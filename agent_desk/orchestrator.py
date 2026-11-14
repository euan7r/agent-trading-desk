"""Runs one research → trade cycle.

    quotes + reconcile with OANDA + exits → News & Data → Macro → Technical → gate
    → Devil's Advocate → Structurer → risk engine → Risk Officer → execution

Execution books every fill in the desk's own book and, when mirroring is on, places
the same order on the OANDA practice account first and books OANDA's fill.

LLMs produce views; everything that sizes, limits or executes is code. One
agent failing costs that pair its trade, never the cycle. A token budget caps
what a cycle can spend.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from datetime import datetime, timezone
from typing import Any
from zoneinfo import ZoneInfo

from agent_desk import alerts
from agent_desk import features as feat
from agent_desk.agents import (
    DevilsAdvocate,
    MacroAnalyst,
    NewsDataAnalyst,
    RiskOfficer,
    Structurer,
    TechnicalAgent,
)
from agent_desk.broker import PaperBroker
from agent_desk.config import Settings
from agent_desk.data import sample
from agent_desk.data.calendar import CalendarService, event_row, events_within
from agent_desk.data.market import MarketData
from agent_desk.data.news import NewsService
from agent_desk.fx import conversion_pairs, currency_exposure, quote_to_account_rate, split
from agent_desk.gate import consensus_gate
from agent_desk.llm.base import LLMClient
from agent_desk.llm.budget import BudgetedLLM, BudgetExceeded
from agent_desk.oanda_trading import OrderRejected, TradeVenue
from agent_desk.reconcile import reconcile
from agent_desk.report import ERROR, NO_TRADE, NOT_EXECUTED, SKIPPED, TRADED, CycleReport, PairOutcome, estimate_cost_usd
from agent_desk.risk import RiskEngine, size_for_risk
from agent_desk.schemas import (
    ClosedTrade,
    CritiqueVerdict,
    Fill,
    GateOutcome,
    Order,
    Quote,
    Setup,
    Side,
    StructureAction,
    TradeIdea,
    TradeProposal,
    new_id,
)
from agent_desk.state import load_broker, save_broker
from agent_desk.storage import EventLog

AGENT_MAX_STEPS = 3  # no tools to call: one answer plus room to repair invalid output
AGENT_MAX_TOKENS = {"news_data": 3000, "macro": 2000, "technical": 1200, "devils_advocate": 1000,
                    "structurer": 800, "risk_officer": 800}


def conviction_scale(conviction: float, min_conviction: float, floor: float) -> float:
    """Size multiplier from conviction: `floor` at the minimum allowed conviction, 1.0 at full conviction."""
    if min_conviction >= 1:
        return 1.0
    frac = (conviction - min_conviction) / (1 - min_conviction)
    return min(max(floor + (1 - floor) * frac, floor), 1.0)


def round_units(units: float, lot_step: int) -> int:
    return max(int(math.floor(units / lot_step) * lot_step), 0)


def atr_levels(side: Side, entry: float, atr: float, stop_multiple: float, reward_multiple: float) -> tuple[float, float]:
    """Stop and target for a trade with no technical levels."""
    dist = atr * stop_multiple
    return entry - side.sign * dist, entry + side.sign * dist * reward_multiple


class Orchestrator:
    def __init__(
        self,
        settings: Settings,
        llm: LLMClient,
        market: MarketData,
        calendar: CalendarService,
        news: NewsService,
        log: EventLog,
        *,
        dry_run: bool = False,
        playbook: str = "",
        now: Callable[[], datetime] | None = None,
        venue: TradeVenue | None = None,
        notifier: alerts.Notifier | None = None,
    ):
        self.s = settings
        self.market = market
        self.calendar = calendar
        self.news = news
        self.log = log
        self.dry_run = dry_run
        self.venue = None if dry_run else venue        # dry runs never touch OANDA
        self.notifier = None if dry_run else notifier  # or anyone's phone
        self._venue_ok = True
        self._report: CycleReport | None = None
        self._now = now or (lambda: datetime.now(timezone.utc))
        self.llm = BudgetedLLM(llm, settings.budget.max_tokens_per_cycle)
        self.engine = RiskEngine(settings.risk, settings.account.currency)

        def make(cls, key: str, **extra: Any):
            return cls(
                self.llm,
                settings.llm.model_for(getattr(settings.agents, key)),
                max_steps=AGENT_MAX_STEPS,
                max_tokens=AGENT_MAX_TOKENS[key],
                event_log=log,
                **extra,
            )

        self.news_agent = make(NewsDataAnalyst, "news_data")
        self.macro_agent = make(MacroAnalyst, "macro")
        self.technical_agent = make(TechnicalAgent, "technical", playbook=playbook)
        self.advocate = make(DevilsAdvocate, "devils_advocate")
        self.structurer = make(Structurer, "structurer")
        self.risk_officer = make(RiskOfficer, "risk_officer")

    # ------------------------------------------------------------ helpers

    def _event(self, type: str, payload: Any, agent: str | None = None) -> None:
        if hasattr(payload, "model_dump"):
            payload = payload.model_dump(mode="json")
        self.log.log(type=type, payload=payload, desk="fx", agent=agent)

    def alert(self, text: str) -> None:
        """Send a Telegram alert if alerts are on. A failed alert is logged, never raised."""
        if self.notifier is None:
            return
        if not self.notifier.send(text):
            reason = getattr(self.notifier, "last_error", None) or "send failed"
            self._event("flag", {"kind": "alert_failed", "detail": reason})

    def _flag(self, kind: str, detail: str, instrument: str | None = None) -> None:
        """Something a human should look at: logged as a `flag` event and shown in the report."""
        self._event("flag", {"kind": kind, "instrument": instrument, "detail": detail})
        if self._report is not None:
            self._report.flags.append(f"{kind}" + (f" [{instrument}]" if instrument else "") + f": {detail}")

    def _record_exit(self, trade: ClosedTrade, report: CycleReport) -> None:
        self.log.record_closed_trade(trade)
        self._event("exit", trade)
        report.exits.append(trade)
        self.alert(alerts.trade_closed(trade, self.s.account.currency))

    def _quotes_fresh(self, quotes: dict[str, Quote], pairs: list[str], now: datetime) -> bool:
        limit = self.s.execution.max_quote_age_minutes * 60
        return all(p in quotes and (now - quotes[p].time).total_seconds() <= limit for p in pairs)

    # ------------------------------------------------------------ the cycle

    def run_cycle(self, pairs: list[str] | None = None) -> CycleReport:
        s, now = self.s, self._now()
        universe = s.universe.instruments
        pairs = [p.upper().replace("/", "_") for p in (pairs or universe)]
        unknown = [p for p in pairs if p not in universe]
        if unknown:
            raise ValueError(f"{unknown} not in the desk universe {universe}")

        self.llm.used = 0  # the budget is per cycle
        run_id = new_id("run")
        self.log.run_id = run_id
        usage_mark = self.log.last_usage_id()
        report = CycleReport(
            run_id=run_id, started_at=now, mode="dry-run" if self.dry_run else "live",
            token_budget=s.budget.max_tokens_per_cycle, account_ccy=s.account.currency,
            mirror=self.venue is not None,
        )
        self._report = report
        self._event("cycle_start", {"pairs": pairs, "mode": report.mode})

        # 1. quotes, exits, equity ------------------------------------------------
        all_pairs = universe + conversion_pairs(universe, s.account.currency)
        quotes = self.market.get_quotes(all_pairs)
        if self.dry_run:  # every dry run starts from a clean book so it shows the whole pipeline
            broker, last_day = PaperBroker(s.account.currency, s.account.starting_equity, s.execution.slippage_pips), None
        else:
            broker, last_day = load_broker(self.log, s.account.currency, s.account.starting_equity, s.execution.slippage_pips)
        missing = [p.instrument for p in broker.positions.values() if p.instrument not in quotes]
        if missing:
            raise RuntimeError(f"No quote for open position(s) {missing}; cannot mark the book.")

        # OANDA is the source of truth: book whatever it closed before anything else is decided.
        self._venue_ok = True
        if self.venue is not None:
            outcome = reconcile(broker, self.venue, s.account.currency, s.execution.reconcile_closed_count)
            self._venue_ok = outcome.ok
            for f in outcome.flags:
                self._flag(f.kind, f.detail, f.instrument)
            for trade in outcome.closed:
                self._record_exit(trade, report)

        trading_day = now.astimezone(ZoneInfo(s.schedule.timezone)).date().isoformat()
        if last_day != trading_day:
            broker.roll_day(quotes)

        report.market_open = self.dry_run or self._quotes_fresh(quotes, pairs, now)
        if report.market_open:
            done = len(broker.closed_trades)
            broker.check_exits(quotes)  # paper only positions; mirrored ones are closed by OANDA
            for trade in broker.closed_trades[done:]:
                self._record_exit(trade, report)

        report.equity_start = broker.snapshot(quotes)
        self.log.record_snapshot(report.equity_start)
        self._save(broker, trading_day)
        if self.engine.kill_switch_hit(report.equity_start):
            limit = self.engine.daily_loss_limit(report.equity_start)
            report.notes.append(f"Kill switch: day P&L {report.equity_start.daily_pnl:+,.2f} has reached the daily "
                                f"loss limit of -{limit:,.2f}. The risk engine rejects every new trade today.")
            self._event("kill_switch", {"daily_pnl": report.equity_start.daily_pnl, "limit": limit})
            self.alert(alerts.kill_switch(report.equity_start.daily_pnl, limit, s.account.currency))

        # 2. calendar and news ---------------------------------------------------
        released, upcoming, cal_errors = self.calendar.window(
            now, s.data.calendar_back_days, s.data.calendar_forward_days, s.data.max_calendar_events
        )
        news, news_errors = self.news.recent(now, s.data.news_lookback_hours, s.data.max_news_items)
        if self.dry_run and not (released or upcoming or news):
            released, upcoming = sample.calendar(now)
            news = sample.news(now)
            report.sample_data = True
        report.data_errors = cal_errors + news_errors
        report.data = {"released": len(released), "upcoming": len(upcoming), "news": len(news)}
        self.log.store_raw("calendar", [e.model_dump(mode="json") for e in released + upcoming])
        self.log.store_raw("news", [n.model_dump(mode="json") for n in news])

        # 3. price features per pair ---------------------------------------------
        outcomes = {p: PairOutcome(instrument=p) for p in pairs}
        report.pairs = list(outcomes.values())
        features: dict[str, dict[str, Any]] = {}
        daily_atr: dict[str, float | None] = {}
        for pair in pairs:
            try:
                if pair not in quotes:
                    raise RuntimeError("no quote")
                daily = self.market.get_candles(pair, "D", 250)
                h4 = self.market.get_candles(pair, "H4", 150)
                features[pair] = feat.build_features(
                    pair, daily, h4, now, s.structure.atr_period, price=quotes[pair].mid, params=s.features
                )
                daily_atr[pair] = feat.atr([c for c in daily if c.complete], s.structure.atr_period)
            except Exception as exc:
                outcomes[pair].stop(ERROR, "market_data", f"{type(exc).__name__}: {exc}")
        report.sample_data = report.sample_data or bool(getattr(self.market, "used_sample", False))
        live = [p for p in pairs if p in features]

        # 4-5. cycle wide research: one News & Data call, one Macro call -----------
        macro_report = None
        try:
            if not live:
                raise RuntimeError("no pair has market data")
            report.brief = self.news_agent.analyse(
                released, upcoming, news, s.data.currencies, now.strftime("%A %d %B %Y %H:%M UTC"), report.data_errors
            ).output
            macro_report = self.macro_agent.analyse(
                report.brief, {p: feat.price_summary(features[p]) for p in live}, live
            ).output
        except Exception as exc:
            stage = "news_data" if report.brief is None else "macro"
            report.notes.append(f"Research failed at {stage}: {type(exc).__name__}: {exc}. No trades this cycle.")
            self._event("agent_error", {"stage": stage, "error": f"{type(exc).__name__}: {exc}"})
            self.alert(alerts.cycle_error(stage, f"{type(exc).__name__}: {exc}. No trades this cycle."))
            for pair in live:
                outcomes[pair].stop(SKIPPED, stage, "cycle wide research failed")

        # 6-9. per pair ----------------------------------------------------------
        if macro_report is not None:
            upcoming_rows = [event_row(e) for e in upcoming]
            next_24h = [event_row(e) for e in events_within(upcoming, now, 24)]
            for pair in live:
                out = outcomes[pair]
                if self.llm.exhausted:
                    out.stop(SKIPPED, "budget", "cycle token budget spent before this pair")
                    continue
                try:
                    self._run_pair(pair, out, macro_report, features[pair], daily_atr[pair], quotes, broker,
                                   upcoming_rows, next_24h, report.market_open, trading_day)
                except BudgetExceeded as exc:
                    out.stop(SKIPPED, out.stage, str(exc))
                except Exception as exc:  # one pair failing never takes the cycle down
                    out.stop(ERROR, out.stage, f"{type(exc).__name__}: {exc}")
                    self._event("agent_error", {"instrument": pair, "stage": out.stage, "error": out.detail})
                    self.alert(alerts.cycle_error(f"{pair} {out.stage}", out.detail))
                self._event("pair_outcome", out)
                if out.technical is not None:  # every view is kept, traded or not, for setup attribution
                    self.log.record_technical_view(
                        out.technical, out.gate.outcome.value if out.gate else None, out.status, out.stage
                    )

        # wrap up ---------------------------------------------------------------
        report.equity_end = broker.snapshot(quotes)
        self.log.record_snapshot(report.equity_end)
        self._save(broker, trading_day)
        report.usage = self.log.usage_for_run(usage_mark)
        report.tokens_used = self.llm.used
        report.budget_hit = self.llm.exhausted
        report.cost_usd = estimate_cost_usd(report.usage, s.budget.prices)
        report.cost_account = self._usd_to_account(report.cost_usd, quotes)
        self._event("cycle_report", report)
        self.alert(alerts.cycle_summary(report))
        return report

    # ------------------------------------------------------------ one pair

    def _run_pair(self, pair, out, macro_report, features, atr_d, quotes, broker, upcoming_rows, next_24h,
                  market_open, trading_day) -> None:
        s = self.s
        quote = quotes[pair]

        out.stage = "macro"
        out.macro = macro_report.for_pair(pair)
        if out.macro is None:
            out.stop(ERROR, "macro", "macro analyst returned no view for this pair")
            return
        if pair in broker.positions:
            out.stop(SKIPPED, "book", "position already open; managed by its stop and target")
            return

        out.stage = "technical"
        quote_ctx = {"bid": quote.bid, "ask": quote.ask, "mid": quote.mid}
        out.technical = self.technical_agent.analyse(pair, features, quote_ctx).output

        out.stage = "gate"
        out.gate = consensus_gate(pair, out.macro.bias, out.technical.bias, s.gate)
        self._event("gate", out.gate)
        if not out.gate.trade:
            out.stop(NO_TRADE, "gate", out.gate.reason)
            return
        side = out.gate.direction
        agreed = out.gate.outcome is GateOutcome.AGREE
        out.conviction = (out.macro.conviction + out.technical.conviction) / 2 if agreed else out.macro.conviction
        out.setup = out.technical.setup if agreed else Setup.MACRO_ONLY  # what this trade is attributed to
        idea = TradeIdea(
            author="consensus_gate", instrument=pair, direction=side, thesis=out.macro.thesis,
            catalysts=out.macro.catalysts, invalidation=out.macro.invalidation, conviction=out.conviction,
        )
        self._event("trade_idea", idea)

        out.stage = "devils_advocate"
        views = {"macro": out.macro.model_dump(mode="json"), "technical": out.technical.model_dump(mode="json"),
                 "gate": out.gate.reason}
        out.critique = self.advocate.challenge(
            idea.model_dump(mode="json", include={"instrument", "direction", "thesis", "catalysts", "invalidation", "conviction"}),
            views, upcoming_rows,
        ).output
        out.conviction = max(out.conviction - out.critique.conviction_penalty, 0.0)  # can only go down
        if out.critique.verdict is CritiqueVerdict.KILL:
            out.stop(NO_TRADE, "devils_advocate", "killed: " + out.critique.counter_arguments[0])
            return
        size_mult = out.gate.size_multiplier
        if out.critique.verdict is CritiqueVerdict.REDUCE:
            size_mult *= s.structure.reduce_multiplier
        if out.conviction < s.risk.min_conviction:
            out.stop(NO_TRADE, "devils_advocate",
                     f"conviction {out.conviction:.2f} below the desk minimum {s.risk.min_conviction:.2f} after challenge")
            return

        out.stage = "structure"
        entry = quote.ask if side is Side.LONG else quote.bid  # market order: the entry is the live price
        if agreed:
            decision = self.structurer.structure({
                "instrument": pair, "direction": side.value, "live_quote": quote_ctx,
                "technical_view": out.technical.model_dump(mode="json"),
                "macro_thesis": out.macro.thesis, "counter_arguments": out.critique.counter_arguments,
                "daily_atr": atr_d, "min_reward_to_risk": s.risk.min_reward_to_risk,
                "max_stop_daily_atr": s.risk.max_stop_atr,
            }).output
            if decision.action is StructureAction.WAIT:
                out.stop(NO_TRADE, "structure", "waiting for entry: " + decision.rationale)
                return
            stop, target, rationale = decision.stop, decision.target, decision.rationale
            out.levels_source = "structurer"
        else:
            if not atr_d:
                out.stop(ERROR, "structure", "no daily ATR to set levels from")
                return
            stop, target = atr_levels(side, entry, atr_d, s.structure.atr_stop_multiple, s.structure.atr_reward_multiple)
            rationale = (f"Macro only: stop {s.structure.atr_stop_multiple:g}x daily ATR, "
                         f"target {s.structure.atr_reward_multiple:g}x the stop distance.")
            out.levels_source = "atr_rules"

        snap = broker.snapshot(quotes)
        conv = quote_to_account_rate(pair, quotes, s.account.currency)
        scale = size_mult * conviction_scale(out.conviction, s.risk.min_conviction, s.structure.min_conviction_scale)
        base_units = size_for_risk(snap.equity, s.risk.max_risk_per_trade_pct, abs(entry - stop), conv, s.structure.lot_step)
        units = round_units(base_units * scale, s.structure.lot_step)
        if units <= 0:
            out.stop(NO_TRADE, "structure", "position size rounds to zero")
            return
        proposal = TradeProposal(
            idea_id=idea.id, instrument=pair, side=side, units=units, entry_price=entry,
            stop_loss=stop, take_profit=target, conviction=out.conviction, rationale=rationale,
            setup=out.setup, gate_path=out.gate.outcome,
            advocate_reduced=out.critique.verdict is CritiqueVerdict.REDUCE,
        )
        out.proposal = proposal
        self._event("trade_proposal", proposal)

        out.stage = "risk_engine"
        verdict = self.engine.evaluate(proposal, snap, quotes, daily_atr=atr_d)
        out.engine_verdict = verdict.summary()
        self._event("risk_verdict", verdict)
        if not verdict.approved:
            out.stop(NO_TRADE, "risk_engine", verdict.summary())
            return

        out.stage = "risk_officer"
        book = [(p.instrument, p.units) for p in snap.positions]
        ccys = set(split(pair))
        out.review = self.risk_officer.review({
            "proposal": proposal.model_dump(mode="json", exclude={"id", "idea_id", "created_at"}),
            "engine_verdict": verdict.summary(),
            "equity": round(snap.equity, 2),
            "account_currency": s.account.currency,
            "book": {
                "positions": [{"instrument": i, "units": u} for i, u in book],
                "net_currency_exposure": currency_exposure(book, quotes, s.account.currency),
                "net_currency_exposure_after_trade": currency_exposure(
                    book + [(pair, side.sign * units)], quotes, s.account.currency
                ),
            },
            "events_next_24h": [e for e in next_24h if e["ccy"] in ccys],
        }).output
        self._event("risk_review", out.review)
        mult = out.review.effective_multiplier
        final_units = round_units(units * mult, s.structure.lot_step)
        if final_units <= 0:
            out.stop(NO_TRADE, "risk_officer", "rejected: " + out.review.reasons[0])
            return
        if final_units != units:
            proposal = proposal.model_copy(update={"units": final_units, "officer_reduced": True})
            out.proposal = proposal

        out.stage = "execution"
        if not market_open:
            out.stop(NOT_EXECUTED, "execution", "approved, but the market is closed so no order was sent")
            return
        order = Order(proposal_id=proposal.id, instrument=pair, side=side, units=final_units,
                      stop_loss=proposal.stop_loss, take_profit=proposal.take_profit, **proposal.tags())
        self._event("order", order)  # logged before it is sent, so an order is never on OANDA but not in the log
        out.fill = self._execute(order, quotes, broker)
        if out.fill is None:
            out.stop(NOT_EXECUTED, "execution", "OANDA practice refused the order, so nothing was booked")
            return
        self._event("fill", out.fill)
        self._save(broker, trading_day)
        venue = f"OANDA trade {out.fill.oanda_trade_id}" if out.fill.oanda_trade_id else "paper"
        out.stop(TRADED, "execution",
                 f"{side.value} {out.fill.units:,} units, {out.gate.outcome.value}, setup {out.setup.value}, {venue}")
        self.alert(alerts.trade_opened(out))

    def _execute(self, order: Order, quotes: dict[str, Quote], broker: PaperBroker) -> Fill | None:
        """Book the order. With mirroring on, OANDA practice fills it first and the book takes OANDA's fill.

        OANDA unavailable → paper fill, flagged. OANDA refuses the order → nothing is booked (None).
        """
        inst = order.instrument
        if self.venue is None:
            return broker.execute(order, quotes)
        if not self._venue_ok:
            self._flag("mirror_fallback", "the OANDA account could not be reconciled this cycle; filled on paper only", inst)
            return broker.execute(order, quotes)
        try:
            trade = self.venue.place_market_order(
                inst, order.side.sign * order.units, order.stop_loss, order.take_profit, order.proposal_id
            )
        except OrderRejected as exc:
            self._flag("oanda_rejected", f"OANDA practice refused the order: {exc}", inst)
            return None
        except Exception as exc:
            self._flag("mirror_fallback", f"OANDA unavailable ({type(exc).__name__}); filled on paper only", inst)
            return broker.execute(order, quotes)
        if abs(trade.units) != order.units:
            self._flag("units_mismatch", f"ordered {order.units:,} units, OANDA filled {abs(trade.units):,}", inst)
            order = order.model_copy(update={"units": abs(trade.units)})
        return broker.execute(order, quotes, price=trade.price, oanda_trade_id=trade.id)

    # ------------------------------------------------------------ misc

    def _save(self, broker: PaperBroker, trading_day: str) -> None:
        if not self.dry_run:
            save_broker(self.log, broker, trading_day)

    def _usd_to_account(self, usd: float, quotes: dict[str, Quote]) -> float | None:
        ccy = self.s.account.currency.upper()
        if ccy == "USD":
            return usd
        if f"{ccy}_USD" in quotes:
            return usd / quotes[f"{ccy}_USD"].mid
        if f"USD_{ccy}" in quotes:
            return usd * quotes[f"USD_{ccy}"].mid
        return None
