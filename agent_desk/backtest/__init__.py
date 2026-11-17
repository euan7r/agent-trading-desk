"""Backtest of the playbook's setups as mechanical rules. Pure code, no LLM, no orders.

    python -m agent_desk.backtest download      fetch ten years of OANDA practice candles (resumable)
    python -m agent_desk.backtest run           in sample and walk forward evaluation, writes the report
    python -m agent_desk.backtest run --use-holdout   also the sealed 2024+ period (every use is logged)
    python -m agent_desk.backtest pin           the simple pin bar study (v2), never touches the holdout
"""
