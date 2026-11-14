# agent-trading-desk

A multi-agent trading firm modelled on a sales and trading desk: research, structuring, risk and execution agents that debate, check each other's work and paper trade FX, with performance tracked against benchmarks.

Work in progress.

## Setup

1. Clone the repo and open the folder in VS Code.
2. Create a virtual environment and install dependencies:
   ```
   python -m venv .venv
   .venv\Scripts\activate
   pip install -r requirements.txt
   ```
3. Copy `.env.example`, rename the copy to `.env`, and fill in your keys. `.env` is ignored by git.
4. Find your OANDA practice account ID:
   ```
   python scripts/get_oanda_account.py
   ```
   Paste the ID into `OANDA_ACCOUNT_ID` in `.env`.
