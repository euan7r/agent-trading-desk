import pytest

from agent_desk.config import RiskSettings
from agent_desk.schemas import Quote


@pytest.fixture
def quotes():
    """A GBP account's view of the market."""
    return {
        "EUR_USD": Quote(instrument="EUR_USD", bid=1.0800, ask=1.0801),
        "GBP_USD": Quote(instrument="GBP_USD", bid=1.2500, ask=1.2501),
        "USD_JPY": Quote(instrument="USD_JPY", bid=150.00, ask=150.02),
        "GBP_JPY": Quote(instrument="GBP_JPY", bid=187.50, ask=187.53),
    }


@pytest.fixture
def limits():
    return RiskSettings()
