"""Check that your .env keys work. Costs a fraction of a penny.

Usage (from the project folder, with .venv active):
    python scripts/check_connections.py
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from agent_desk.config import load_settings  # noqa: E402
from agent_desk.fx import conversion_pairs  # noqa: E402

OK, FAIL = "[ OK ]", "[FAIL]"


def check_anthropic(settings) -> bool:
    if not settings.secrets.anthropic_api_key:
        print(f"{FAIL} Anthropic: ANTHROPIC_API_KEY is empty in .env")
        return False
    try:
        from agent_desk.llm import Message, TextBlock, make_client

        client = make_client(settings)
        resp = client.complete(
            model=settings.llm.fast_model,
            system="Reply with the single word OK.",
            messages=[Message("user", [TextBlock("ping")])],
            tools=[],
            max_tokens=5,
        )
        print(f"{OK} Anthropic: {resp.model} replied '{resp.text.strip()}' "
              f"({resp.usage.input_tokens}+{resp.usage.output_tokens} tokens)")
        return True
    except Exception as exc:
        print(f"{FAIL} Anthropic: {type(exc).__name__}: {exc}")
        return False


def check_oanda(settings) -> bool:
    s = settings.secrets
    if not s.oanda_api_token or not s.oanda_account_id:
        print(f"{FAIL} OANDA: OANDA_API_TOKEN or OANDA_ACCOUNT_ID is empty in .env")
        return False
    try:
        from agent_desk.market import OandaFeed

        feed = OandaFeed(s.oanda_api_token, s.oanda_account_id, s.oanda_env)
        acct = feed.get_account_summary()
        print(f"{OK} OANDA: account {acct['id']} | {acct['currency']} | balance {float(acct['balance']):,.2f}")
        if acct["currency"] != settings.account.currency:
            print(f"       Note: set currency = \"{acct['currency']}\" under [account] in config/settings.toml")

        pairs = settings.universe.instruments + conversion_pairs(
            settings.universe.instruments, acct["currency"]
        )
        quotes = feed.get_quotes(pairs)
        for inst in pairs:
            q = quotes.get(inst)
            print(f"       {inst}: " + (f"{q.bid} / {q.ask}" if q else "no price (market may be closed)"))
        return True
    except Exception as exc:
        print(f"{FAIL} OANDA: {type(exc).__name__}: {exc}")
        if "504" in str(exc) or "503" in str(exc):
            print("       OANDA's server is down, often weekend maintenance. Try again later.")
        return False


def main() -> None:
    settings = load_settings()
    results = [check_anthropic(settings), check_oanda(settings)]
    sys.exit(0 if all(results) else 1)


if __name__ == "__main__":
    main()
