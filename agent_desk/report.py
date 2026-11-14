"""The cycle report: what one research → trade cycle read, decided and did."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from agent_desk.schemas import (
    ClosedTrade,
    Critique,
    DataBrief,
    Fill,
    GateDecision,
    MacroView,
    PortfolioSnapshot,
    RiskReview,
    Setup,
    TechnicalView,
    TradeProposal,
)

TRADED = "traded"
NO_TRADE = "no_trade"
NOT_EXECUTED = "not_executed"
SKIPPED = "skipped"
ERROR = "error"


class PairOutcome(BaseModel):
    instrument: str
    status: str = SKIPPED
    stage: str = "start"           # last stage reached
    detail: str = ""
    macro: MacroView | None = None
    technical: TechnicalView | None = None
    gate: GateDecision | None = None
    conviction: float | None = None
    setup: Setup | None = None        # what a trade on this pair is attributed to
    critique: Critique | None = None
    levels_source: str | None = None  # "structurer" or "atr_rules"
    proposal: TradeProposal | None = None
    engine_verdict: str | None = None
    review: RiskReview | None = None
    fill: Fill | None = None

    def stop(self, status: str, stage: str, detail: str) -> PairOutcome:
        self.status, self.stage, self.detail = status, stage, detail
        return self


class CycleReport(BaseModel):
    run_id: str
    started_at: datetime
    mode: str                      # "live" or "dry-run"
    market_open: bool = True
    sample_data: bool = False
    mirror: bool = False           # orders are also placed on the OANDA practice account
    flags: list[str] = Field(default_factory=list)  # mismatches and fallbacks a human should look at
    data: dict[str, int] = Field(default_factory=dict)
    data_errors: list[str] = Field(default_factory=list)
    brief: DataBrief | None = None
    exits: list[ClosedTrade] = Field(default_factory=list)
    pairs: list[PairOutcome] = Field(default_factory=list)
    equity_start: PortfolioSnapshot | None = None
    equity_end: PortfolioSnapshot | None = None
    usage: list[dict[str, Any]] = Field(default_factory=list)
    tokens_used: int = 0
    token_budget: int = 0
    budget_hit: bool = False
    cost_usd: float = 0.0
    cost_account: float | None = None
    account_ccy: str = "GBP"
    notes: list[str] = Field(default_factory=list)

    @property
    def trades(self) -> list[PairOutcome]:
        return [p for p in self.pairs if p.status == TRADED]


def estimate_cost_usd(usage: list[dict[str, Any]], prices: dict[str, tuple[float, float]]) -> float:
    total = 0.0
    for row in usage:
        price = next((p for key, p in prices.items() if key in row["model"]), None)
        if price:
            total += row["input_tokens"] / 1e6 * price[0] + row["output_tokens"] / 1e6 * price[1]
    return total


def _px(x: float | None) -> str:
    return "-" if x is None else f"{x:.5f}".rstrip("0").rstrip(".")


def render(r: CycleReport) -> str:
    L: list[str] = []
    add = L.append
    bar = "=" * 78
    add(bar)
    add(f"CYCLE REPORT  {r.run_id}  {r.started_at:%Y-%m-%d %H:%M} UTC  [{r.mode.upper()}]")
    add(bar)
    if r.mode == "dry-run":
        add("DRY RUN: scripted demo LLM, no API calls, no spend. Nothing below is a market view.")
    if r.sample_data:
        add("SAMPLE DATA: no cached market data, calendar or news found; synthetic data was used.")
    if not r.market_open:
        add("MARKET CLOSED: quotes are stale. Research ran in full; no orders were sent.")
    if r.mirror:
        add("MIRROR: orders are also placed on the OANDA practice account; OANDA is the source of truth.")
    for note in r.notes:
        add(f"NOTE: {note}")
    if r.flags:
        add("")
        add(f"FLAGS ({len(r.flags)})")
        for flag in r.flags:
            add(f"  ! {flag}")

    add("")
    add("DATA READ")
    d = r.data
    add(f"  Calendar: {d.get('released', 0)} releases (last 7d), {d.get('upcoming', 0)} scheduled (next 7d)"
        f" | Headlines: {d.get('news', 0)}")
    for e in r.data_errors:
        add(f"  ! {e}")
    if r.brief:
        add(f"  Brief: {r.brief.summary}")
        for i in r.brief.impulses:
            add(f"    {i.currency}: {i.impulse.value} ({i.strength:.2f}) | rates: {i.rate_expectations}")
        if r.brief.upcoming_risk_events:
            add("  Risk events: " + "; ".join(r.brief.upcoming_risk_events[:6]))

    if r.exits:
        add("")
        add("EXITS (stops and targets hit since last cycle)")
        for t in r.exits:
            r_mult = f", {t.r_multiple:+.2f}R" if t.r_multiple is not None else ""
            add(f"  {t.instrument} {t.side.value} {t.units:,} closed at {_px(t.exit_price)} ({t.reason}):"
                f" {t.pnl:+,.2f} {r.account_ccy}{r_mult}, setup {t.setup.value}")

    add("")
    add("VIEWS AND GATE")
    add(f"  {'Pair':<9}{'Macro':<16}{'Technical':<12}{'Gate':<16}Size")
    for p in r.pairs:
        macro = f"{p.macro.bias.value} {p.macro.conviction:.2f}" if p.macro else "-"
        tech = p.technical.bias.value if p.technical else "-"
        gate = p.gate.outcome.value if p.gate else "-"
        size = f"{p.gate.size_multiplier:g}x" if p.gate and p.gate.trade else "-"
        add(f"  {p.instrument:<9}{macro:<16}{tech:<12}{gate:<16}{size}")

    add("")
    add("DECISIONS")
    for p in r.pairs:
        add(f"  {p.instrument}: {p.status.upper()} at {p.stage}. {p.detail}")
        if p.macro and p.gate and p.gate.trade:
            add(f"      thesis: {p.macro.thesis}")
        if p.technical and p.technical.bias.value != "neutral":
            add(f"      technical setup: {p.technical.setup.value}")
        if p.critique:
            add(f"      devil's advocate: {p.critique.verdict.value}, penalty {p.critique.conviction_penalty:.2f}"
                f" → conviction {p.conviction:.2f}")
            for c in p.critique.counter_arguments[:3]:
                add(f"        - {c}")
        if p.proposal:
            pr = p.proposal
            add(f"      proposal: {pr.side.value} {pr.units:,} @ {_px(pr.entry_price)} stop {_px(pr.stop_loss)}"
                f" target {_px(pr.take_profit)} (R:R {pr.reward_to_risk:.2f}, levels from {p.levels_source})")
        if p.engine_verdict:
            add(f"      risk engine: {p.engine_verdict}")
        if p.review:
            add(f"      risk officer: {p.review.decision.value} x{p.review.effective_multiplier:g}:"
                f" {'; '.join(p.review.reasons[:2])}")
        if p.fill:
            venue = f" (OANDA practice trade {p.fill.oanda_trade_id})" if p.fill.oanda_trade_id else ""
            add(f"      FILLED {p.fill.side.value} {p.fill.units:,} @ {_px(p.fill.price)}{venue}")

    add("")
    add("BOOK")
    if r.equity_start and r.equity_end:
        add(f"  Equity {r.equity_start.equity:,.2f} → {r.equity_end.equity:,.2f} {r.account_ccy}"
            f" | day P&L {r.equity_end.daily_pnl:+,.2f}")
        for pos in r.equity_end.positions:
            venue = f" | OANDA {pos.oanda_trade_id}" if pos.oanda_trade_id else (" | paper only" if r.mirror else "")
            add(f"  {pos.instrument}: {pos.units:+,} @ {_px(pos.avg_price)} stop {_px(pos.stop_loss)}"
                f" target {_px(pos.take_profit)}{venue}")
        if not r.equity_end.positions:
            add("  No open positions.")

    add("")
    add("COST")
    for u in r.usage:
        add(f"  {u['agent']:<20}{u['model']:<22}{u['calls']} call(s)  {u['input_tokens']:>7,} in"
            f"  {u['output_tokens']:>6,} out")
    cost = f"${r.cost_usd:.4f}"
    if r.cost_account is not None and r.account_ccy != "USD":
        cost += f" ≈ {r.cost_account:.4f} {r.account_ccy}"
    add(f"  Tokens {r.tokens_used:,} of {r.token_budget:,} budget | estimated cost {cost}"
        + (" | BUDGET HIT: later calls were skipped" if r.budget_hit else ""))
    add(bar)
    return "\n".join(L)
