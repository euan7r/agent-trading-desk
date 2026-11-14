"""Load settings.toml plus secrets from .env into one typed object."""

from __future__ import annotations

import os
import tomllib
from pathlib import Path

from dotenv import load_dotenv
from pydantic import BaseModel, Field

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_SETTINGS = PROJECT_ROOT / "config" / "settings.toml"


class AccountSettings(BaseModel):
    currency: str = "GBP"
    starting_equity: float = 100_000.0


class UniverseSettings(BaseModel):
    instruments: list[str] = Field(default_factory=lambda: ["EUR_USD", "GBP_USD", "USD_JPY"])


class LLMSettings(BaseModel):
    provider: str = "anthropic"
    fast_model: str = "claude-haiku-5-5"
    default_model: str = "claude-sonnet-5-5"
    deep_model: str = "claude-opus-5-5"
    max_tokens: int = 2048
    max_agent_steps: int = 8


class RiskSettings(BaseModel):
    max_risk_per_trade_pct: float = 0.5
    max_open_positions: int = 3
    max_gross_leverage: float = 5.0
    max_instrument_leverage: float = 3.0
    daily_loss_limit_pct: float = 2.0
    min_reward_to_risk: float = 1.5
    min_conviction: float = 0.55


class ExecutionSettings(BaseModel):
    slippage_pips: float = 0.2


class StorageSettings(BaseModel):
    db_path: str = "data/desk.db"


class Secrets(BaseModel):
    anthropic_api_key: str = ""
    oanda_api_token: str = ""
    oanda_account_id: str = ""
    oanda_env: str = "practice"


class Settings(BaseModel):
    account: AccountSettings = Field(default_factory=AccountSettings)
    universe: UniverseSettings = Field(default_factory=UniverseSettings)
    llm: LLMSettings = Field(default_factory=LLMSettings)
    risk: RiskSettings = Field(default_factory=RiskSettings)
    execution: ExecutionSettings = Field(default_factory=ExecutionSettings)
    storage: StorageSettings = Field(default_factory=StorageSettings)
    secrets: Secrets = Field(default_factory=Secrets, repr=False)

    @property
    def db_file(self) -> Path:
        path = Path(self.storage.db_path)
        return path if path.is_absolute() else PROJECT_ROOT / path


def load_settings(path: Path | str = DEFAULT_SETTINGS, env_file: Path | str | None = None) -> Settings:
    """Read the TOML config and the .env secrets."""
    data: dict = {}
    path = Path(path)
    if path.exists():
        with path.open("rb") as fh:
            data = tomllib.load(fh)

    load_dotenv(env_file or PROJECT_ROOT / ".env", override=False)
    data["secrets"] = {
        "anthropic_api_key": os.getenv("ANTHROPIC_API_KEY", "").strip(),
        "oanda_api_token": os.getenv("OANDA_API_TOKEN", "").strip(),
        "oanda_account_id": os.getenv("OANDA_ACCOUNT_ID", "").strip(),
        "oanda_env": os.getenv("OANDA_ENV", "practice").strip() or "practice",
    }
    return Settings.model_validate(data)
