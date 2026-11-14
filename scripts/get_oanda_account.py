"""Print the OANDA account IDs linked to the token in .env.

Usage (from the project folder):
    python scripts/get_oanda_account.py
"""

import os
import sys

import requests
from dotenv import load_dotenv

HOSTS = {
    "practice": "https://api-fxpractice.oanda.com",
    "live": "https://api-fxtrade.oanda.com",
}


def main() -> None:
    load_dotenv()
    token = os.getenv("OANDA_API_TOKEN")
    env = os.getenv("OANDA_ENV", "practice")

    if not token:
        sys.exit("OANDA_API_TOKEN is missing. Add it to your .env file first.")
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
