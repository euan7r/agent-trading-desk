"""Print the OANDA account IDs linked to the token in .env.

Usage (from the project folder):
    python scripts/get_oanda_account.py
"""

import os
import sys
from pathlib import Path

import requests
from dotenv import dotenv_values, load_dotenv

ENV_PATH = Path(__file__).resolve().parent.parent / ".env"

HOSTS = {
    "practice": "https://api-fxpractice.oanda.com",
    "live": "https://api-fxtrade.oanda.com",
}


def main() -> None:
    if not ENV_PATH.exists():
        sys.exit(f"No .env file found at {ENV_PATH}")

    load_dotenv(ENV_PATH, override=True)
    token = (os.getenv("OANDA_API_TOKEN") or "").strip()
    env = (os.getenv("OANDA_ENV") or "practice").strip()

    if not token:
        found = {k: ("set" if v else "empty") for k, v in dotenv_values(ENV_PATH).items()}
        print(f"Read {ENV_PATH}")
        print(f"Keys found (values hidden): {found or 'none'}")
        sys.exit("OANDA_API_TOKEN is missing or empty. Check the line reads OANDA_API_TOKEN=yourtoken and the file is saved.")
    if env not in HOSTS:
        sys.exit(f"OANDA_ENV must be 'practice' or 'live', got '{env}'.")

    resp = requests.get(
        f"{HOSTS[env]}/v3/accounts",
        headers={"Authorization": f"Bearer {token}"},
        timeout=10,
    )
    if resp.status_code == 401:
        sys.exit("OANDA rejected the token. Check it was copied fully and is a practice token.")
    resp.raise_for_status()

    accounts = resp.json().get("accounts", [])
    if not accounts:
        sys.exit("No accounts found for this token.")

    print(f"Accounts on {env}:")
    for acc in accounts:
        print(f"  {acc['id']}")
    print("\nCopy the ID into OANDA_ACCOUNT_ID in your .env file.")


if __name__ == "__main__":
    main()
