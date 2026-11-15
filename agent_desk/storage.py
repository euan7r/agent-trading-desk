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

from agent_desk.schemas import ClosedTrade, PortfolioSnapshot, TechnicalView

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
    proposal_id  TEXT,
    setup             TEXT NOT NULL DEFAULT 'none',
    initial_risk      REAL,     -- account currency at risk between the fill and the stop
    r_multiple        REAL,     -- pnl / initial_risk
    gate_path         TEXT,     -- agree (macro and technical) or macro_only
    conviction        REAL,     -- final conviction, after the Devil's Advocate
    advocate_reduced  INTEGER NOT NULL DEFAULT 0,
    officer_reduced   INTEGER NOT NULL DEFAULT 0,
    oanda_trade_id    TEXT      -- the mirrored trade on OANDA practice; NULL = paper only
);

-- Every view the Technical agent produced, traded or not, and where its pair ended up.
CREATE TABLE IF NOT EXISTS technical_views (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    ts            TEXT NOT NULL,
    run_id        TEXT,
    instrument    TEXT NOT NULL,
    bias          TEXT NOT NULL,
    setup         TEXT NOT NULL,
    conviction    REAL NOT NULL,
    gate_outcome  TEXT,
    status        TEXT NOT NULL,   -- the pair's outcome: traded, no_trade, not_executed, skipped, error
    stage         TEXT NOT NULL,   -- the stage that outcome was decided at
    payload       TEXT NOT NULL    -- the full TechnicalView
);
CREATE INDEX IF NOT EXISTS idx_views_setup ON technical_views(setup, ts);

-- Desk state that must survive a restart (broker book). One JSON blob per key.
CREATE TABLE IF NOT EXISTS state (
    key      TEXT PRIMARY KEY,
    ts       TEXT NOT NULL,
    payload  TEXT NOT NULL
);

-- Latest copy of everything fetched from the network, so dry runs work offline.
CREATE TABLE IF NOT EXISTS data_cache (
    key         TEXT PRIMARY KEY,
    fetched_at  TEXT NOT NULL,
    payload     TEXT NOT NULL
);

-- Exactly what each cycle's agents were shown, so any analysis can be replayed.
CREATE TABLE IF NOT EXISTS raw_data (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    ts       TEXT NOT NULL,
    run_id   TEXT,
    kind     TEXT NOT NULL,
    payload  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_raw_run ON raw_data(run_id, kind);
"""


# Attribution columns added with playbook v1; `_migrate` adds them to older databases.
CLOSED_TRADE_COLUMNS = {
    "setup": "TEXT NOT NULL DEFAULT 'none'",
    "initial_risk": "REAL",
    "r_multiple": "REAL",
    "gate_path": "TEXT",
    "conviction": "REAL",
    "advocate_reduced": "INTEGER NOT NULL DEFAULT 0",
    "officer_reduced": "INTEGER NOT NULL DEFAULT 0",
    "oanda_trade_id": "TEXT",
}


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
        self._migrate()
        self._conn.commit()

    def _migrate(self) -> None:
        """Add columns that databases created by earlier sessions do not have yet."""
        have = {row["name"] for row in self._conn.execute("PRAGMA table_info(closed_trades)")}
        for name, decl in CLOSED_TRADE_COLUMNS.items():
            if name not in have:
                self._conn.execute(f"ALTER TABLE closed_trades ADD COLUMN {name} {decl}")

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
            " opened_at, closed_at, proposal_id, setup, initial_risk, r_multiple, gate_path, conviction,"
            " advocate_reduced, officer_reduced, oanda_trade_id)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                t.instrument, t.side.value, t.units, t.entry_price, t.exit_price, t.pnl, t.reason,
                t.opened_at.isoformat(), t.closed_at.isoformat(), t.proposal_id,
                t.setup.value, t.initial_risk, t.r_multiple, t.gate_path.value if t.gate_path else None,
                t.conviction, int(t.advocate_reduced), int(t.officer_reduced), t.oanda_trade_id,
            ),
        )

    def record_technical_view(self, view: TechnicalView, gate_outcome: str | None, status: str, stage: str) -> None:
        self._exec(
            "INSERT INTO technical_views (ts, run_id, instrument, bias, setup, conviction, gate_outcome,"
            " status, stage, payload) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                _now(), self.run_id, view.instrument, view.bias.value, view.setup.value, view.conviction,
                gate_outcome, status, stage, view.model_dump_json(),
            ),
        )

    def set_state(self, key: str, payload: Any) -> None:
        self._exec(
            "INSERT OR REPLACE INTO state (key, ts, payload) VALUES (?, ?, ?)",
            (key, _now(), json.dumps(payload, default=str)),
        )

    def cache_put(self, key: str, payload: Any, fetched_at: datetime | None = None) -> None:
        self._exec(
            "INSERT OR REPLACE INTO data_cache (key, fetched_at, payload) VALUES (?, ?, ?)",
            (key, fetched_at.isoformat() if fetched_at else _now(), json.dumps(payload, default=str)),
        )

    def store_raw(self, kind: str, items: Any) -> None:
        self._exec(
            "INSERT INTO raw_data (ts, run_id, kind, payload) VALUES (?, ?, ?, ?)",
            (_now(), self.run_id, kind, json.dumps(items, default=str)),
        )

    # ------------------------------------------------------------ reads

    def get_state(self, key: str) -> Any | None:
        with self._lock:
            row = self._conn.execute("SELECT payload FROM state WHERE key = ?", (key,)).fetchone()
        return json.loads(row["payload"]) if row else None

    def cache_get(self, key: str) -> tuple[Any, datetime] | None:
        """Cached payload and when it was fetched, or None."""
        with self._lock:
            row = self._conn.execute(
                "SELECT payload, fetched_at FROM data_cache WHERE key = ?", (key,)
            ).fetchone()
        if row is None:
            return None
        return json.loads(row["payload"]), datetime.fromisoformat(row["fetched_at"])

    def raw_data(self, run_id: str, kind: str) -> Any | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT payload FROM raw_data WHERE run_id = ? AND kind = ? ORDER BY id DESC LIMIT 1",
                (run_id, kind),
            ).fetchone()
        return json.loads(row["payload"]) if row else None

    def usage_for_run(self, since_id: int) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT agent, model, COUNT(*) AS calls, SUM(input_tokens) AS input_tokens,"
                " SUM(output_tokens) AS output_tokens FROM llm_usage WHERE id > ? GROUP BY agent, model"
                " ORDER BY MIN(id)",
                (since_id,),
            ).fetchall()
        return [dict(r) for r in rows]

    def last_usage_id(self) -> int:
        with self._lock:
            row = self._conn.execute("SELECT COALESCE(MAX(id), 0) AS m FROM llm_usage").fetchone()
        return int(row["m"])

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

    def events(
        self, type: str | None = None, run_id: str | None = None, contains: str | None = None,
        limit: int = 1000, newest_first: bool = True,
    ) -> list[dict[str, Any]]:
        """Events filtered by type, run and a substring of the payload (e.g. a proposal id)."""
        where, params = [], []
        for clause, value in (("type = ?", type), ("run_id = ?", run_id)):
            if value is not None:
                where.append(clause)
                params.append(value)
        if contains:
            where.append("instr(payload, ?) > 0")
            params.append(contains)
        sql = "SELECT * FROM events" + (" WHERE " + " AND ".join(where) if where else "")
        sql += f" ORDER BY id {'DESC' if newest_first else 'ASC'} LIMIT ?"
        with self._lock:
            rows = self._conn.execute(sql, (*params, limit)).fetchall()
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

    def technical_views(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute("SELECT * FROM technical_views ORDER BY id").fetchall()
        return [{**dict(r), "payload": json.loads(r["payload"])} for r in rows]
