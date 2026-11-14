"""SQLite event log: the desk's single source of truth.

Every agent output, risk decision, order, fill and equity snapshot lands here.
The dashboard, performance analytics and audit trail all read from this file.
WAL mode lets the dashboard read while the engine writes.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from agent_desk.schemas import ClosedTrade, PortfolioSnapshot

SCHEMA = """
CREATE TABLE IF NOT EXISTS events (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    ts       TEXT NOT NULL,
    run_id   TEXT,
    desk     TEXT,
    agent    TEXT,
    type     TEXT NOT NULL,
    payload  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_events_type ON events(type, ts);

CREATE TABLE IF NOT EXISTS llm_usage (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    ts            TEXT NOT NULL,
    agent         TEXT NOT NULL,
    model         TEXT NOT NULL,
    input_tokens  INTEGER NOT NULL,
    output_tokens INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS equity (
    ts          TEXT PRIMARY KEY,
    balance     REAL NOT NULL,
    unrealised  REAL NOT NULL,
    equity      REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS closed_trades (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    instrument   TEXT NOT NULL,
    side         TEXT NOT NULL,
    units        INTEGER NOT NULL,
    entry_price  REAL NOT NULL,
    exit_price   REAL NOT NULL,
    pnl          REAL NOT NULL,
    reason       TEXT NOT NULL,
    opened_at    TEXT NOT NULL,
    closed_at    TEXT NOT NULL,
    proposal_id  TEXT
);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class EventLog:
    def __init__(self, path: Path | str, run_id: str | None = None):
        self.path = Path(path)
        if str(path) != ":memory:":
            self.path.parent.mkdir(parents=True, exist_ok=True)
        self.run_id = run_id
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(str(path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        if str(path) != ":memory:":
            self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.executescript(SCHEMA)
        self._conn.commit()

    def close(self) -> None:
        self._conn.close()

    def _exec(self, sql: str, params: tuple = ()) -> None:
        with self._lock:
            self._conn.execute(sql, params)
            self._conn.commit()

    # ------------------------------------------------------------ writes

    def log(self, *, type: str, payload: dict[str, Any], desk: str | None = None, agent: str | None = None) -> None:
        self._exec(
            "INSERT INTO events (ts, run_id, desk, agent, type, payload) VALUES (?, ?, ?, ?, ?, ?)",
            (_now(), self.run_id, desk, agent, type, json.dumps(payload, default=str)),
        )

    def log_usage(self, agent: str, model: str, input_tokens: int, output_tokens: int) -> None:
        self._exec(
            "INSERT INTO llm_usage (ts, agent, model, input_tokens, output_tokens) VALUES (?, ?, ?, ?, ?)",
            (_now(), agent, model, input_tokens, output_tokens),
        )

    def record_snapshot(self, snap: PortfolioSnapshot) -> None:
        self._exec(
            "INSERT OR REPLACE INTO equity (ts, balance, unrealised, equity) VALUES (?, ?, ?, ?)",
            (snap.time.isoformat(), snap.balance, snap.unrealised_pnl, snap.equity),
        )

    def record_closed_trade(self, t: ClosedTrade) -> None:
        self._exec(
            "INSERT INTO closed_trades (instrument, side, units, entry_price, exit_price, pnl, reason,"
            " opened_at, closed_at, proposal_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                t.instrument, t.side.value, t.units, t.entry_price, t.exit_price, t.pnl, t.reason,
                t.opened_at.isoformat(), t.closed_at.isoformat(), t.proposal_id,
            ),
        )

    # ------------------------------------------------------------ reads

    def recent_events(self, limit: int = 50, type: str | None = None) -> list[dict[str, Any]]:
        sql = "SELECT * FROM events"
        params: tuple = ()
        if type:
            sql += " WHERE type = ?"
            params = (type,)
        sql += " ORDER BY id DESC LIMIT ?"
        with self._lock:
            rows = self._conn.execute(sql, params + (limit,)).fetchall()
        return [{**dict(r), "payload": json.loads(r["payload"])} for r in rows]

    def usage_by_agent(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT agent, model, COUNT(*) AS calls, SUM(input_tokens) AS input_tokens,"
                " SUM(output_tokens) AS output_tokens FROM llm_usage GROUP BY agent, model"
            ).fetchall()
        return [dict(r) for r in rows]

    def equity_curve(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute("SELECT * FROM equity ORDER BY ts").fetchall()
        return [dict(r) for r in rows]

    def closed_trades(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute("SELECT * FROM closed_trades ORDER BY closed_at").fetchall()
        return [dict(r) for r in rows]
