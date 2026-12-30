"""SQLite-backed structured telemetry storage for production-safe observability."""

import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from src.config.config import settings


def init_telemetry_table(db_path: Path = settings.db_path) -> None:
    """Creates the telemetry_events table and indexes if they do not exist."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(str(db_path), timeout=5.0) as conn:
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS telemetry_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TEXT NOT NULL,
                employee_id TEXT NOT NULL,
                level TEXT NOT NULL,
                logger TEXT NOT NULL,
                message TEXT NOT NULL,
                thread_id TEXT,
                node TEXT,
                tool TEXT,
                model TEXT,
                prompt_tokens INTEGER,
                completion_tokens INTEGER,
                total_tokens INTEGER,
                latency_ms REAL,
                ticket_id TEXT,
                error TEXT,
                payload_json TEXT NOT NULL
            )
            """
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_telemetry_ts ON telemetry_events (timestamp DESC)"
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_telemetry_emp_ts ON telemetry_events (employee_id, timestamp DESC)"
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_telemetry_node_tool ON telemetry_events (node, tool)"
        )


def insert_telemetry_event(payload: dict[str, Any], db_path: Path = settings.db_path) -> None:
    """Persists a single structured JSON log payload into SQLite (fail-safe)."""
    try:
        db_path.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(str(db_path), timeout=3.0) as conn:
            conn.execute(
                """
                INSERT INTO telemetry_events (
                    timestamp, employee_id, level, logger, message,
                    thread_id, node, tool, model,
                    prompt_tokens, completion_tokens, total_tokens, latency_ms,
                    ticket_id, error, payload_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    str(payload.get("timestamp") or datetime.now(timezone.utc).isoformat()),
                    str(payload.get("employee_id") or "SYSTEM").upper(),
                    str(payload.get("level") or "INFO").upper(),
                    str(payload.get("logger") or "it_ops"),
                    str(payload.get("message") or ""),
                    payload.get("thread_id"),
                    payload.get("node"),
                    payload.get("tool"),
                    payload.get("model"),
                    payload.get("prompt_tokens"),
                    payload.get("completion_tokens"),
                    payload.get("total_tokens"),
                    payload.get("latency_ms"),
                    payload.get("ticket_id"),
                    payload.get("error"),
                    json.dumps(payload, default=str),
                ),
            )
    except Exception:
        # Logging must never break application execution
        pass


def query_telemetry_jsonl(
    *,
    date_str: str | None = None,
    employee_ids: list[str] | None = None,
    limit: int = 500,
    db_path: Path = settings.db_path,
) -> list[str]:
    """Queries structured telemetry events as JSONL lines matching JsonFormatter output."""
    if not db_path.exists():
        return []

    clauses: list[str] = []
    params: list[Any] = []

    if date_str:
        clauses.append("timestamp LIKE ?")
        params.append(f"{date_str}%")

    if employee_ids:
        norm = [eid.strip().upper() for eid in employee_ids if eid and eid.strip()]
        if norm:
            placeholders = ",".join("?" for _ in norm)
            clauses.append(f"UPPER(employee_id) IN ({placeholders})")
            params.extend(norm)

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    sql = f"""
        SELECT payload_json
        FROM telemetry_events
        {where_sql}
        ORDER BY timestamp DESC, id DESC
        LIMIT ?
    """
    params.append(max(1, min(limit, 2000)))

    try:
        with sqlite3.connect(str(db_path), timeout=5.0) as conn:
            rows = conn.execute(sql, params).fetchall()
        # Reverse to chronological order for UI charts/logs
        return [str(r[0]) for r in reversed(rows)]
    except Exception:
        return []


def prune_old_telemetry(days: int = 30, db_path: Path = settings.db_path) -> int:
    """Deletes telemetry rows older than ``days`` to keep the SQLite volume lean."""
    cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    try:
        with sqlite3.connect(str(db_path), timeout=5.0) as conn:
            cur = conn.execute("DELETE FROM telemetry_events WHERE timestamp < ?", (cutoff,))
            return cur.rowcount or 0
    except Exception:
        return 0