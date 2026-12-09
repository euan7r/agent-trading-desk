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

    def model_for(self, tier: str) -> str:
        try:
            return {"fast": self.fast_model, "default": self.default_model, "deep": self.deep_model}[tier]
        except KeyError:
            raise ValueError(f"model tier must be fast, default or deep, not '{tier}'") from None


class RiskSettings(BaseModel):
    max_risk_per_trade_pct: float = 0.5
    max_open_positions: int = 3
    max_gross_leverage: float = 5.0
    max_instrument_leverage: float = 3.0
    daily_loss_limit_pct: float = 2.0
    min_reward_to_risk: float = 2.0
    max_stop_atr: float = 1.5               # playbook: no stop wider than this x daily ATR
    min_conviction: float = 0.55
    require_session: bool = True            # refuse entries outside the main sessions
    allowed_sessions: list[str] = ["tokyo", "london", "new_york"]


class ExecutionSettings(BaseModel):
    slippage_pips: float = 0.2
    max_quote_age_minutes: float = 15.0     # older than this = market closed, nothing is executed
    mirror_to_oanda: bool = False           # also place every order on the OANDA practice account
    reconcile_closed_count: int = 50        # how many recently closed OANDA trades to fetch each cycle


class StorageSettings(BaseModel):
    db_path: str = "data/desk.db"
    dry_run_db_path: str = "data/dry_run.db"


class ScheduleSettings(BaseModel):
    run_time: str = "08:00"                 # local time in `timezone`
    timezone: str = "America/New_York"


class BudgetSettings(BaseModel):
    max_tokens_per_cycle: int = 120_000     # input + output; no new LLM calls past this
    # USD per million tokens (input, output), matched by substring of the model name
    prices: dict[str, tuple[float, float]] = Field(
        default_factory=lambda: {"haiku": (0.10, 0.50), "sonnet": (2.0, 10.0), "opus": (4.0, 20.0)}
    )


class GateSettings(BaseModel):
    agree_multiplier: float = 1.0
    macro_only_multiplier: float = 0.5


class StructureSettings(BaseModel):
    atr_period: int = 14
    atr_stop_multiple: float = 1.5          # macro only trades: stop = this x daily ATR
    atr_reward_multiple: float = 2.0        # macro only trades: target = this x stop distance
    reduce_multiplier: float = 0.5          # Devil's Advocate verdict "reduce"
    min_conviction_scale: float = 0.5       # size at the minimum allowed conviction
    lot_step: int = 1000


class FeatureSettings(BaseModel):
    """Thresholds for the code computed flags the Technical agent reads. Distances are in ATRs."""

    pin_bar_wick_ratio: float = 2 / 3       # playbook: wick at least 2/3 of the candle's range
    pin_bar_lookback: int = 3               # report pin bars among this many latest candles
    ema_slope_bars: int = 5                 # EMA slope is measured over this many bars
    ema_flat_atr: float = 0.25              # an EMA that moved less than this over the window is flat
    ema_tangled_atr: float = 0.5            # EMA 20/50 closer than this, or crossed in the window, are tangled
    overlap_bars: int = 5                   # candles averaged for the overlap (chop) ratio


class DataSettings(BaseModel):
    currencies: list[str] = Field(default_factory=lambda: ["USD", "EUR", "GBP", "JPY"])
    calendar_back_days: int = 7
    calendar_forward_days: int = 7
    max_calendar_events: int = 60
    news_lookback_hours: int = 48
    max_news_items: int = 40
    news_feeds: dict[str, str] = Field(
        default_factory=lambda: {
            "Federal Reserve": "https://www.federalreserve.gov/feeds/press_all.xml",
            "ECB": "https://www.ecb.europa.eu/rss/press.html",
            "Bank of England": "https://www.bankofengland.co.uk/rss/news",
            "Bank of Japan": "https://www.boj.or.jp/en/rss/whatsnew.xml",
            "FXStreet": "https://www.fxstreet.com/rss/news",
        }
    )


class AgentTiers(BaseModel):
    """Which model tier each agent runs on: fast, default or deep."""

    news_data: str = "default"
    macro: str = "default"
    technical: str = "default"
    devils_advocate: str = "default"
    structurer: str = "fast"
    risk_officer: str = "default"


class Secrets(BaseModel):
    anthropic_api_key: str = ""
    oanda_api_token: str = ""
    oanda_account_id: str = ""
    oanda_env: str = "practice"
    telegram_bot_token: str = ""
    telegram_chat_id: str = ""


class Settings(BaseModel):
    account: AccountSettings = Field(default_factory=AccountSettings)
    universe: UniverseSettings = Field(default_factory=UniverseSettings)
    llm: LLMSettings = Field(default_factory=LLMSettings)
    risk: RiskSettings = Field(default_factory=RiskSettings)
    execution: ExecutionSettings = Field(default_factory=ExecutionSettings)
    storage: StorageSettings = Field(default_factory=StorageSettings)
    schedule: ScheduleSettings = Field(default_factory=ScheduleSettings)
    budget: BudgetSettings = Field(default_factory=BudgetSettings)
    gate: GateSettings = Field(default_factory=GateSettings)
    structure: StructureSettings = Field(default_factory=StructureSettings)
    features: FeatureSettings = Field(default_factory=FeatureSettings)
    data: DataSettings = Field(default_factory=DataSettings)
    agents: AgentTiers = Field(default_factory=AgentTiers)
    secrets: Secrets = Field(default_factory=Secrets, repr=False)

    @property
    def db_file(self) -> Path:
        return _resolve(self.storage.db_path)

    @property
    def dry_run_db_file(self) -> Path:
        return _resolve(self.storage.dry_run_db_path)


def _resolve(raw: str) -> Path:
    path = Path(raw)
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
        "telegram_bot_token": os.getenv("TELEGRAM_BOT_TOKEN", "").strip(),
        "telegram_chat_id": os.getenv("TELEGRAM_CHAT_ID", "").strip(),
    }
    return Settings.model_validate(data)
