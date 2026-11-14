from agent_desk.agents.base import Agent, AgentFailed, AgentResult
from agent_desk.agents.devils_advocate import DevilsAdvocate
from agent_desk.agents.macro import MacroAnalyst
from agent_desk.agents.news_data import NewsDataAnalyst
from agent_desk.agents.risk_officer import RiskOfficer
from agent_desk.agents.structurer import Structurer
from agent_desk.agents.technical import TechnicalAgent

__all__ = [
    "Agent",
    "AgentFailed",
    "AgentResult",
    "DevilsAdvocate",
    "MacroAnalyst",
    "NewsDataAnalyst",
    "RiskOfficer",
    "Structurer",
    "TechnicalAgent",
]
