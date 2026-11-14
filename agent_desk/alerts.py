"""Alerts to Euan's phone through a Telegram bot. Optional: with no keys in .env nothing is sent.

An alert must never break a cycle, so `send` swallows every failure and reports it
as False. The bot token is part of the request URL, so errors are described by
type and status code only and the URL is never logged.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, Protocol

import requests

from agent_desk.schemas import ClosedTrade

TELEGRAM_URL = "https://api.telegram.org/bot{token}/sendMessage"
MAX_LEN = 3900  # Telegram cuts messages off at 4096 characters


class Notifier(Protocol):
    def send(self, text: str) -> bool: ...


class TelegramNotifier:
    def __init__(self, token: str, chat_id: str, post: Callable[..., Any] | None = None, timeout: float = 10.0):
        if not token or not chat_id:
            raise ValueError("Telegram needs both a bot token and a chat id")
        self._token = token
        self.chat_id = chat_id
        self._post = post or requests.post
        self.timeout = timeout
        self.last_error: str | None = None

    def send(self, text: str) -> bool:
        try:
            resp = self._post(
                TELEGRAM_URL.format(token=self._token),
                json={"chat_id": self.chat_id, "text": text[:MAX_LEN], "disable_web_page_preview": True},
                timeout=self.timeout,
            )
            if resp.status_code >= 400:
                self.last_error = f"Telegram answered {resp.status_code}"
                return False
            self.last_error = None
            return True
        except Exception as exc:  # never let an alert take the desk down
            self.last_error = type(exc).__name__  # not str(exc): it can contain the URL, and so the token
            return False


def make_notifier(token: str, chat_id: str) -> TelegramNotifier | None:
    """A notifier if both keys are set, otherwise None (alerts off)."""
    return TelegramNotifier(token, chat_id) if token and chat_id else None


# ---------------------------------------------------------------- message text


def _px(x: float | None) -> str:
    return "-" if x is None else f"{x:.5f}".rstrip("0").rstrip(".")


def trade_opened(pair) -> str:
    """`pair` is a traded PairOutcome."""
    p, f = pair.proposal, pair.fill
    where = f"OANDA practice trade {f.oanda_trade_id}" if f.oanda_trade_id else "paper only"
    return (
        f"NEW TRADE {pair.instrument} {f.side.value} {f.units:,} @ {_px(f.price)}\n"
        f"Setup {p.setup.value} | gate {p.gate_path.value if p.gate_path else '-'} | conviction {p.conviction:.2f}\n"
        f"Stop {_px(p.stop_loss)} | target {_px(p.take_profit)} | R:R {p.reward_to_risk:.2f}\n"
        f"{where}"
    )


def trade_closed(t: ClosedTrade, ccy: str) -> str:
    r = f"{t.r_multiple:+.2f}R" if t.r_multiple is not None else "R n/a"
    return (
        f"TRADE CLOSED {t.instrument} {t.side.value} {t.units:,} ({t.reason})\n"
        f"{t.pnl:+,.2f} {ccy} | {r} | setup {t.setup.value}\n"
        f"Entry {_px(t.entry_price)} | exit {_px(t.exit_price)}"
    )


def kill_switch(daily_pnl: float, limit: float, ccy: str) -> str:
    return (f"KILL SWITCH: day P&L {daily_pnl:+,.2f} {ccy} has reached the daily loss limit of "
            f"-{limit:,.2f}. No new trades until the next trading day.")


def cycle_error(where: str, detail: str) -> str:
    return f"CYCLE ERROR at {where}: {detail}"[:600]


def cycle_summary(report) -> str:
    """`report` is a CycleReport."""
    lines = [f"CYCLE {report.started_at:%a %d %b %H:%M} UTC [{report.mode}]"]
    if not report.market_open:
        lines.append("Market closed: no orders sent.")
    for p in report.pairs:
        lines.append(f"{p.instrument}: {p.status} at {p.stage}" + (f" ({p.setup.value})" if p.status == "traded" and p.setup else ""))
    if report.exits:
        lines.append(f"Exits: {len(report.exits)}, {sum(t.pnl for t in report.exits):+,.2f} {report.account_ccy}")
    if report.equity_end:
        lines.append(f"Equity {report.equity_end.equity:,.2f} {report.account_ccy} | day P&L {report.equity_end.daily_pnl:+,.2f}"
                     f" | open positions {len(report.equity_end.positions)}")
    if report.flags:
        lines.append(f"Flags ({len(report.flags)}): " + "; ".join(report.flags[:4]))
    lines.append(f"Cost ${report.cost_usd:.4f}, {report.tokens_used:,} tokens")
    return "\n".join(lines)
