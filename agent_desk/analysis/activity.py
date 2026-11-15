"""What the desk did lately, what went wrong, and what it cost. Read from the event log."""

from __future__ import annotations

from typing import Any

from agent_desk.report import estimate_cost_usd
from agent_desk.storage import EventLog

TRADED = "traded"


def cycles(log: EventLog, limit: int = 30) -> list[dict[str, Any]]:
    """One row per cycle, newest first."""
    out = []
    for e in log.events(type="cycle_report", limit=limit):
        r = e["payload"]
        pairs = r.get("pairs", [])
        end = r.get("equity_end") or {}
        out.append({
            "run_id": r["run_id"],
            "started_at": r["started_at"],
            "mode": r.get("mode"),
            "market_open": r.get("market_open"),
            "mirror": r.get("mirror", False),
            "sample_data": r.get("sample_data", False),
            "pairs": len(pairs),
            "traded": sum(p.get("status") == TRADED for p in pairs),
            "errors": sum(p.get("status") == "error" for p in pairs),
            "exits": len(r.get("exits", [])),
            "flags": len(r.get("flags", [])),
            "equity": end.get("equity"),
            "tokens": r.get("tokens_used", 0),
            "cost_usd": r.get("cost_usd", 0.0),
            "budget_hit": r.get("budget_hit", False),
            "outcomes": ", ".join(f"{p['instrument']} {p.get('status')}@{p.get('stage')}" for p in pairs),
            "notes": "; ".join(r.get("notes", [])),
        })
    return out


def conflicts(log: EventLog, limit: int = 200) -> list[dict[str, Any]]:
    """Pairs where macro and technical pointed in opposite directions, so the gate stood aside."""
    out = []
    for e in log.events(type="gate", limit=limit):
        g = e["payload"]
        if g.get("outcome") == "conflict":
            out.append({"time": e["ts"], "run_id": e["run_id"], "instrument": g["instrument"], "reason": g.get("reason")})
    return out


def filtered_setups(log: EventLog) -> list[dict[str, Any]]:
    """Technical views that named a playbook setup which did not become a trade, newest first."""
    out = []
    for v in reversed(log.technical_views()):
        if v["setup"] == "none" or (v["status"] == TRADED and v["bias"] != "neutral"):
            continue
        where = "playbook rule (agent answered neutral)" if v["bias"] == "neutral" else v["stage"]
        out.append({
            "time": v["ts"], "run_id": v["run_id"], "instrument": v["instrument"], "setup": v["setup"],
            "bias": v["bias"], "conviction": v["conviction"], "gate": v["gate_outcome"], "filtered_at": where,
            "reasoning": (v.get("payload") or {}).get("reasoning", ""),
        })
    return out


def flags(log: EventLog, limit: int = 200) -> list[dict[str, Any]]:
    """Reconciliation mismatches, paper fallbacks and failed alerts."""
    return [
        {"time": e["ts"], "run_id": e["run_id"], "kind": e["payload"].get("kind"),
         "instrument": e["payload"].get("instrument"), "detail": e["payload"].get("detail")}
        for e in log.events(type="flag", limit=limit)
    ]


def errors(log: EventLog, limit: int = 200) -> list[dict[str, Any]]:
    """Agent failures, stale data and kill switch hits."""
    out = []
    for kind in ("agent_error", "data_stale", "kill_switch"):
        for e in log.events(type=kind, limit=limit):
            p = e["payload"]
            detail = p.get("error") or p.get("key") or ", ".join(f"{k} {v}" for k, v in p.items())
            out.append({"time": e["ts"], "run_id": e["run_id"], "kind": kind,
                        "where": " ".join(str(x) for x in (p.get("instrument"), p.get("stage")) if x), "detail": detail})
    return sorted(out, key=lambda r: r["time"], reverse=True)


# ---------------------------------------------------------------- costs


def cost_by_agent(log: EventLog, prices: dict[str, tuple[float, float]]) -> list[dict[str, Any]]:
    """Calls, tokens and estimated spend per agent and model, across every cycle in the log."""
    out = []
    for row in log.usage_by_agent():
        out.append({**row, "tokens": row["input_tokens"] + row["output_tokens"],
                    "cost_usd": estimate_cost_usd([row], prices)})
    return sorted(out, key=lambda r: r["cost_usd"], reverse=True)


def cost_by_cycle(log: EventLog, prices: dict[str, tuple[float, float]], limit: int = 100) -> list[dict[str, Any]]:
    """Tokens and estimated spend per cycle, newest first, re-priced at today's price table."""
    out = []
    for e in log.events(type="cycle_report", limit=limit):
        r = e["payload"]
        usage = r.get("usage", [])
        out.append({
            "run_id": r["run_id"], "started_at": r["started_at"], "mode": r.get("mode"),
            "calls": sum(u.get("calls", 0) for u in usage),
            "input_tokens": sum(u.get("input_tokens", 0) for u in usage),
            "output_tokens": sum(u.get("output_tokens", 0) for u in usage),
            "tokens": r.get("tokens_used", 0), "budget": r.get("token_budget", 0),
            "cost_usd": estimate_cost_usd(usage, prices),
        })
    return out


def cost_totals(by_cycle: list[dict[str, Any]]) -> dict[str, Any]:
    n = len(by_cycle)
    total = sum(c["cost_usd"] for c in by_cycle)
    return {"cycles": n, "tokens": sum(c["tokens"] for c in by_cycle), "cost_usd": total,
            "avg_cost_usd": total / n if n else 0.0}
