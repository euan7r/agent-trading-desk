"""FX arithmetic: pip sizes and converting P&L into the account currency."""

from __future__ import annotations

from collections.abc import Mapping

from agent_desk.schemas import Quote


def split(instrument: str) -> tuple[str, str]:
    base, quote = instrument.upper().split("_")
    return base, quote


def pip_size(instrument: str) -> float:
    _, quote = split(instrument)
    return 0.01 if quote == "JPY" else 0.0001


def quote_to_account_rate(instrument: str, quotes: Mapping[str, Quote], account_ccy: str) -> float:
    """How many units of account currency one unit of the pair's quote currency is worth.

    EUR_USD with a GBP account: P&L arrives in USD, so we need USD→GBP,
    which is 1 / GBP_USD mid.
    """
    _, quote_ccy = split(instrument)
    account_ccy = account_ccy.upper()
    if quote_ccy == account_ccy:
        return 1.0

    direct = f"{quote_ccy}_{account_ccy}"
    if direct in quotes:
        return quotes[direct].mid

    inverse = f"{account_ccy}_{quote_ccy}"
    if inverse in quotes:
        return 1.0 / quotes[inverse].mid

    raise KeyError(
        f"Need a {direct} or {inverse} quote to convert {instrument} P&L into {account_ccy}"
    )


def conversion_pairs(instruments: list[str], account_ccy: str) -> list[str]:
    """Extra pairs to subscribe to so every instrument's P&L can be converted."""
    needed = []
    for inst in instruments:
        _, quote_ccy = split(inst)
        if quote_ccy != account_ccy.upper():
            needed.append(f"{account_ccy.upper()}_{quote_ccy}")
    return sorted(set(needed) - set(instruments))
