"""The shared language of the desk.

Every agent reads and writes these models. Free text between agents is where
multi-agent systems break, so anything that crosses a desk boundary is typed
and validated here.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field, field_validator, model_validator


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:10]}"


class Side(StrEnum):
    LONG = "long"
    SHORT = "short"

    @property
    def sign(self) -> int:
        return 1 if self is Side.LONG else -1


class Horizon(StrEnum):
    INTRADAY = "intraday"
    DAYS = "days"
    WEEKS = "weeks"


class Setup(StrEnum):
    """Which playbook strategy a view or trade belongs to. Performance is measured per setup."""

    PIN_BAR_REJECTION = "pin_bar_rejection"
    PIN_BAR_SIMPLE = "pin_bar_simple"  # backtest only: the stripped down daily pin bar study
    BREAK_AND_RECLAIM = "break_and_reclaim"  # the pre-registered sequence in config/
    FLAG_BREAK = "flag_break"  # the 4H flag, with the thresholds phase 1 fitted to Euan's eye
    FAKEOUT = "fakeout"
    TREND_CONTINUATION = "trend_continuation"
    MACRO_ONLY = "macro_only"  # set by the desk for trades the gate let through on macro alone
    NONE = "none"


class GateOutcome(StrEnum):
    AGREE = "agree"                    # full size
    MACRO_ONLY = "macro_only"          # half size
    TECHNICAL_ONLY = "technical_only"  # no trade
    CONFLICT = "conflict"              # no trade
    NO_VIEW = "no_view"                # both neutral


class TradeTags(BaseModel):
    """Attribution that rides unchanged from proposal to order to position to closed trade."""

    setup: Setup = Setup.NONE
    gate_path: GateOutcome | None = None      # agree (both desks) or macro_only
    conviction: float | None = Field(None, ge=0, le=1, description="Final conviction, after the challenge")
    advocate_reduced: bool = False            # the Devil's Advocate cut the size
    officer_reduced: bool = False             # the Risk Officer cut the size

    def tags(self) -> dict[str, Any]:
        return {name: getattr(self, name) for name in TradeTags.model_fields}


# ---------------------------------------------------------------- market data


class Quote(BaseModel):
    instrument: str
    bid: float = Field(gt=0)
    ask: float = Field(gt=0)
    time: datetime = Field(default_factory=utcnow)

    @model_validator(mode="after")
    def _ask_above_bid(self) -> Quote:
        if self.ask < self.bid:
            raise ValueError("ask must be >= bid")
        return self

    @property
    def mid(self) -> float:
        return (self.bid + self.ask) / 2

    @property
    def spread(self) -> float:
        return self.ask - self.bid


class Candle(BaseModel):
    time: datetime
    open: float
    high: float
    low: float
    close: float
    volume: int = 0
    complete: bool = True


# ---------------------------------------------------------------- research → structuring


class TradeIdea(BaseModel):
    """A directional view from a research agent. No sizing yet."""

    id: str = Field(default_factory=lambda: new_id("idea"))
    created_at: datetime = Field(default_factory=utcnow)
    desk: str = "fx"
    author: str = Field(description="Agent that produced the idea")
    instrument: str = Field(description="OANDA format, e.g. EUR_USD")
    direction: Side
    thesis: str = Field(min_length=20, description="Why this trade, in two to five sentences")
    catalysts: list[str] = Field(default_factory=list, description="Events or data that could move it")
    invalidation: str = Field(min_length=5, description="What would prove the thesis wrong")
    conviction: float = Field(ge=0, le=1, description="0 to 1")
    horizon: Horizon = Horizon.DAYS

    @field_validator("instrument")
    @classmethod
    def _instrument_format(cls, v: str) -> str:
        v = v.upper().replace("/", "_")
        parts = v.split("_")
        if len(parts) != 2 or not all(len(p) == 3 for p in parts):
            raise ValueError("instrument must look like EUR_USD")
        return v


class TradeProposal(TradeTags):
    """A structured, sized trade ready for the risk desk."""

    id: str = Field(default_factory=lambda: new_id("prop"))
    idea_id: str
    created_at: datetime = Field(default_factory=utcnow)
    instrument: str
    side: Side
    units: int = Field(gt=0, description="Base currency units, e.g. 10000 = one mini lot")
    entry_price: float = Field(gt=0, description="Expected entry; market orders fill at bid/ask")
    stop_loss: float = Field(gt=0)
    take_profit: float = Field(gt=0)
    conviction: float = Field(ge=0, le=1)
    rationale: str = ""

    @model_validator(mode="after")
    def _levels_consistent(self) -> TradeProposal:
        if self.side is Side.LONG and not (self.stop_loss < self.entry_price < self.take_profit):
            raise ValueError("long needs stop < entry < take profit")
        if self.side is Side.SHORT and not (self.take_profit < self.entry_price < self.stop_loss):
            raise ValueError("short needs take profit < entry < stop")
        return self

    @property
    def stop_distance(self) -> float:
        return abs(self.entry_price - self.stop_loss)

    @property
    def reward_to_risk(self) -> float:
        return abs(self.take_profit - self.entry_price) / self.stop_distance


# ---------------------------------------------------------------- risk


class RiskCheck(BaseModel):
    name: str
    passed: bool
    detail: str


class RiskVerdict(BaseModel):
    proposal_id: str
    approved: bool
    checks: list[RiskCheck]
    created_at: datetime = Field(default_factory=utcnow)

    @property
    def failures(self) -> list[RiskCheck]:
        return [c for c in self.checks if not c.passed]

    def summary(self) -> str:
        if self.approved:
            return "APPROVED"
        return "REJECTED: " + "; ".join(f"{c.name} ({c.detail})" for c in self.failures)


# ---------------------------------------------------------------- execution


class Order(TradeTags):
    id: str = Field(default_factory=lambda: new_id("ord"))
    proposal_id: str | None = None
    instrument: str
    side: Side
    units: int = Field(gt=0)
    stop_loss: float | None = None
    take_profit: float | None = None
    created_at: datetime = Field(default_factory=utcnow)


class Fill(BaseModel):
    order_id: str
    instrument: str
    side: Side
    units: int
    price: float
    time: datetime = Field(default_factory=utcnow)
    realised_pnl: float = 0.0  # account currency, non-zero when the fill reduces a position
    oanda_trade_id: str | None = None  # set when the fill came from the OANDA practice account


class Position(TradeTags):
    instrument: str
    units: int  # signed: positive long, negative short
    avg_price: float
    stop_loss: float | None = None
    take_profit: float | None = None
    opened_at: datetime = Field(default_factory=utcnow)
    proposal_id: str | None = None
    initial_risk: float | None = None  # account currency lost if the stop is hit, fixed at the fill
    oanda_trade_id: str | None = None  # the mirrored trade on OANDA practice; None = paper only

    @property
    def side(self) -> Side:
        return Side.LONG if self.units > 0 else Side.SHORT


class ClosedTrade(TradeTags):
    instrument: str
    side: Side
    units: int
    entry_price: float
    exit_price: float
    pnl: float  # account currency
    reason: str
    opened_at: datetime
    closed_at: datetime = Field(default_factory=utcnow)
    proposal_id: str | None = None
    initial_risk: float | None = None  # account currency, this trade's share of the position's risk
    r_multiple: float | None = None    # pnl / initial_risk
    oanda_trade_id: str | None = None


class PortfolioSnapshot(BaseModel):
    time: datetime = Field(default_factory=utcnow)
    balance: float
    unrealised_pnl: float
    equity: float
    day_start_equity: float
    positions: list[Position]

    @property
    def daily_pnl(self) -> float:
        return self.equity - self.day_start_equity


# ---------------------------------------------------------------- raw inputs (session 2)


class CalendarEvent(BaseModel):
    """One scheduled economic release. Values stay as published strings ("0.3%", "178K")."""

    time: datetime
    time_known: bool = True
    currency: str
    country: str
    event: str
    actual: str | None = None
    consensus: str | None = None
    previous: str | None = None
    high_impact: bool = False

    @property
    def released(self) -> bool:
        return self.actual is not None


class NewsItem(BaseModel):
    source: str
    title: str
    summary: str = ""
    url: str = ""
    published: datetime | None = None


# ---------------------------------------------------------------- research views (session 2)


class Bias(StrEnum):
    LONG = "long"
    SHORT = "short"
    NEUTRAL = "neutral"

    @property
    def side(self) -> Side | None:
        return {Bias.LONG: Side.LONG, Bias.SHORT: Side.SHORT}.get(self)


class Impulse(StrEnum):
    BULLISH = "bullish"
    BEARISH = "bearish"
    NEUTRAL = "neutral"


class ReleaseKind(StrEnum):
    SURPRISE = "surprise"          # clear miss or beat against consensus
    SHOCK = "shock"                # large, regime relevant, unscheduled or far outside the range
    CONTINUATION = "continuation"  # in line, confirms the existing trend
    NOISE = "noise"                # no information for FX


class ReleaseRead(BaseModel):
    event: str
    currency: str
    kind: ReleaseKind
    impulse: Impulse = Field(description="Effect on that currency")
    note: str = Field(description="One sentence: what it means and why")


class CurrencyImpulse(BaseModel):
    currency: str
    impulse: Impulse
    strength: float = Field(ge=0, le=1)
    rate_expectations: str = Field(
        description="Central bank pricing nuance, e.g. 'hike priced, but guidance dovish'"
    )
    summary: str


class DataBrief(BaseModel):
    """News & Data Analyst output: what the data and headlines mean for each currency."""

    releases: list[ReleaseRead] = Field(default_factory=list, max_length=20)
    impulses: list[CurrencyImpulse] = Field(min_length=1)
    upcoming_risk_events: list[str] = Field(default_factory=list)
    summary: str = Field(min_length=20)


class MacroView(BaseModel):
    instrument: str
    bias: Bias
    conviction: float = Field(ge=0, le=1)
    thesis: str = Field(min_length=20)
    catalysts: list[str] = Field(default_factory=list)
    invalidation: str = Field(min_length=5)


class MacroReport(BaseModel):
    """One macro call covers every pair."""

    views: list[MacroView] = Field(min_length=1)

    def for_pair(self, instrument: str) -> MacroView | None:
        return next((v for v in self.views if v.instrument.upper().replace("/", "_") == instrument), None)


class TechnicalView(BaseModel):
    instrument: str
    bias: Bias
    setup: Setup = Field(description="The playbook setup this view is based on, or 'none'")
    conviction: float = Field(ge=0, le=1)
    entry_low: float | None = Field(None, gt=0, description="Bottom of the entry zone")
    entry_high: float | None = Field(None, gt=0, description="Top of the entry zone")
    stop: float | None = Field(None, gt=0)
    target: float | None = Field(None, gt=0)
    valid_until: str = Field("next cycle", description="When the setup expires")
    reasoning: str = Field(min_length=10)

    @model_validator(mode="after")
    def _levels_when_directional(self) -> TechnicalView:
        if self.setup is Setup.MACRO_ONLY:
            raise ValueError("setup 'macro_only' is assigned by the desk; pick a playbook setup or 'none'")
        if self.bias is Bias.NEUTRAL:
            return self
        if self.setup is Setup.NONE:
            raise ValueError("a long or short view must name its playbook setup; with no setup, answer neutral")
        if None in (self.entry_low, self.entry_high, self.stop, self.target):
            raise ValueError("a long or short view needs entry_low, entry_high, stop and target")
        if self.entry_low > self.entry_high:
            raise ValueError("entry_low must be <= entry_high")
        if self.bias is Bias.LONG and not (self.stop < self.entry_low and self.target > self.entry_high):
            raise ValueError("long needs stop below the entry zone and target above it")
        if self.bias is Bias.SHORT and not (self.stop > self.entry_high and self.target < self.entry_low):
            raise ValueError("short needs stop above the entry zone and target below it")
        return self


# ---------------------------------------------------------------- consensus gate


class GateDecision(BaseModel):
    instrument: str
    outcome: GateOutcome
    direction: Side | None = None
    size_multiplier: float = Field(ge=0, le=1)
    reason: str

    @property
    def trade(self) -> bool:
        return self.direction is not None and self.size_multiplier > 0


# ---------------------------------------------------------------- challenge, structure, risk review


class CritiqueVerdict(StrEnum):
    PROCEED = "proceed"
    REDUCE = "reduce"
    KILL = "kill"


class Critique(BaseModel):
    counter_arguments: list[str] = Field(min_length=1)
    conviction_penalty: float = Field(ge=0, le=0.3, description="Subtracted from conviction; never negative")
    verdict: CritiqueVerdict


class StructureAction(StrEnum):
    ENTER_NOW = "enter_now"
    WAIT = "wait"


class StructureDecision(BaseModel):
    action: StructureAction = Field(description="'wait' if price is not at a sensible entry right now")
    entry: float = Field(gt=0)
    stop: float = Field(gt=0)
    target: float = Field(gt=0)
    rationale: str = Field(min_length=10)


class ReviewDecision(StrEnum):
    APPROVE = "approve"
    REDUCE = "reduce"
    REJECT = "reject"


class RiskReview(BaseModel):
    decision: ReviewDecision
    size_multiplier: float = Field(ge=0, le=1, description="1 = full size, 0 = nothing")
    reasons: list[str] = Field(min_length=1)

    @property
    def effective_multiplier(self) -> float:
        """Code reading of the review: it can only ever make the trade smaller."""
        if self.decision is ReviewDecision.REJECT:
            return 0.0
        return min(self.size_multiplier, 1.0)  # an "approve" with a cut attached is still a cut
