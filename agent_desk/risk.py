"""The risk engine: hard limits in plain code.

The risk *agent* can critique a trade and argue against it, but it can never
approve something this engine rejects. Every check runs on every proposal and
is recorded, so a rejection always says exactly which limit was hit.
"""

from __future__ import annotations

import math
from collections.abc import Mapping

from agent_desk.config import RiskSettings
from agent_desk.features import active_sessions
from agent_desk.fx import quote_to_account_rate
from agent_desk.schemas import PortfolioSnapshot, Quote, RiskCheck, RiskVerdict, TradeProposal

MAX_ENTRY_DRIFT_PCT = 0.5  # entry level must be within this % of the live mid


def size_for_risk(
    equity: float, risk_pct: float, stop_distance: float, quote_to_account: float, lot_step: int = 1000
) -> int:
    """Units such that hitting the stop loses `risk_pct` % of equity, rounded down to lot_step."""
    if stop_distance <= 0:
        raise ValueError("stop distance must be positive")
    risk_amount = equity * risk_pct / 100
    loss_per_unit = stop_distance * quote_to_account
    units = math.floor(risk_amount / loss_per_unit / lot_step) * lot_step
    return max(units, 0)


class RiskEngine:
    def __init__(self, limits: RiskSettings, account_ccy: str):
        self.limits = limits
        self.account_ccy = account_ccy

    def _notional(self, instrument: str, units: int, quotes: Mapping[str, Quote]) -> float:
        """Absolute position value in account currency."""
        conv = quote_to_account_rate(instrument, quotes, self.account_ccy)
        return abs(units) * quotes[instrument].mid * conv

    def daily_loss_limit(self, snap: PortfolioSnapshot) -> float:
        return snap.day_start_equity * self.limits.daily_loss_limit_pct / 100

    def kill_switch_hit(self, snap: PortfolioSnapshot) -> bool:
        """True once the day's loss has reached the limit: no new trades until the next trading day."""
        return snap.daily_pnl <= -self.daily_loss_limit(snap)

    def evaluate(
        self, p: TradeProposal, snap: PortfolioSnapshot, quotes: Mapping[str, Quote],
        daily_atr: float | None = None,
    ) -> RiskVerdict:
        L = self.limits
        checks: list[RiskCheck] = []

        def check(name: str, passed: bool, detail: str) -> None:
            checks.append(RiskCheck(name=name, passed=passed, detail=detail))

        equity = snap.equity
        quote = quotes.get(p.instrument)
        existing = next((pos for pos in snap.positions if pos.instrument == p.instrument), None)

        # 1. kill switch
        loss_limit = self.daily_loss_limit(snap)
        check(
            "daily_loss_limit",
            not self.kill_switch_hit(snap),
            f"day P&L {snap.daily_pnl:,.2f} vs limit -{loss_limit:,.2f}",
        )

        # 2. market data present
        check("live_quote", quote is not None, "have quote" if quote else f"no quote for {p.instrument}")
        if quote is None:
            return RiskVerdict(proposal_id=p.id, approved=False, checks=checks)

        try:
            conv = quote_to_account_rate(p.instrument, quotes, self.account_ccy)
        except KeyError as exc:
            check("fx_conversion", False, str(exc))
            return RiskVerdict(proposal_id=p.id, approved=False, checks=checks)

        # 3. conviction and payoff
        check("min_conviction", p.conviction >= L.min_conviction, f"{p.conviction:.2f} vs {L.min_conviction:.2f}")
        check(
            "min_reward_to_risk",
            p.reward_to_risk >= L.min_reward_to_risk - 1e-9,  # a target at exactly the minimum passes despite float rounding
            f"{p.reward_to_risk:.2f} vs {L.min_reward_to_risk:.2f}",
        )

        # 4. levels make sense against the live market
        drift_pct = abs(p.entry_price - quote.mid) / quote.mid * 100
        check("entry_near_market", drift_pct <= MAX_ENTRY_DRIFT_PCT, f"entry {drift_pct:.2f}% from mid")
        check(
            "stop_outside_spread",
            p.stop_distance >= 3 * quote.spread,
            f"stop {p.stop_distance:.5f} vs 3x spread {3 * quote.spread:.5f}",
        )

        # playbook: no stop wider than max_stop_atr x daily ATR. No ATR means no way to tell, so it fails.
        if daily_atr and daily_atr > 0:
            stop_atr = p.stop_distance / daily_atr
            check("max_stop_atr", stop_atr <= L.max_stop_atr * (1 + 1e-9), f"stop {stop_atr:.2f}x daily ATR vs max {L.max_stop_atr:.2f}x")
        else:
            check("max_stop_atr", False, "no daily ATR to measure the stop against")

        # the session gate. Measured, not assumed: across 2014-2023 on 28 pairs the same setup entered
        # outside the main sessions averaged about 0.15R a trade worse than inside them, in both the
        # in sample and the walk forward years (reports/backtest_session_flag_1h.md). Dead hours mean
        # wide spreads and poor fills, and this is the cheapest way not to pay for them.
        if L.require_session:
            open_now = active_sessions(p.created_at)
            wanted = [s for s in open_now if s in L.allowed_sessions]
            check("session_open", bool(wanted),
                  f"{', '.join(wanted)} open" if wanted else
                  f"no allowed session open at {p.created_at:%H:%M} UTC")

        # 5. risk per trade
        risk_amount = p.units * p.stop_distance * conv
        max_risk = equity * L.max_risk_per_trade_pct / 100
        check("risk_per_trade", risk_amount <= max_risk, f"risks {risk_amount:,.2f} vs max {max_risk:,.2f}")

        # 6. no flipping through a new idea
        conflicting = existing is not None and existing.side != p.side
        check(
            "no_opposite_position",
            not conflicting,
            f"existing {existing.side.value} position must be closed first" if conflicting else "ok",
        )

        # 7. position count
        open_after = len(snap.positions) + (0 if existing else 1)
        check("max_open_positions", open_after <= L.max_open_positions, f"{open_after} vs {L.max_open_positions}")

        # 8. leverage, per instrument and gross
        new_units = (existing.units if existing else 0) + p.side.sign * p.units
        inst_lev = self._notional(p.instrument, new_units, quotes) / equity
        check(
            "instrument_leverage",
            inst_lev <= L.max_instrument_leverage,
            f"{inst_lev:.2f}x vs {L.max_instrument_leverage:.2f}x",
        )

        gross = sum(
            self._notional(pos.instrument, pos.units, quotes)
            for pos in snap.positions
            if pos.instrument != p.instrument
        ) + self._notional(p.instrument, new_units, quotes)
        gross_lev = gross / equity
        check("gross_leverage", gross_lev <= L.max_gross_leverage, f"{gross_lev:.2f}x vs {L.max_gross_leverage:.2f}x")

        return RiskVerdict(proposal_id=p.id, approved=all(c.passed for c in checks), checks=checks)
