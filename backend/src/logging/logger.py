"""Structured JSON logging with stdout, SQLite telemetry persistence, and daily file fallback."""

import json
import logging
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from src.config.config import settings
from src.database.telemetry import init_telemetry_table, insert_telemetry_event, query_telemetry_jsonl

STRUCTURED_FIELDS = (
    "employee_id",
    "thread_id",
    "node",
    "tool",
    "tool_args",
    "tool_status",
    "assignee_id",
    "ticket_id",
    "jira_issue_key",
    "support_team",
    "prompt_tokens",
    "completion_tokens",
    "total_tokens",
    "model",
    "latency_ms",
    "batch_run_id",
    "interval_seconds",
    "error",
    "error_type",
)

_TELEMETRY_INITIALIZED = False


def _ensure_telemetry_ready() -> None:
    global _TELEMETRY_INITIALIZED
    if not _TELEMETRY_INITIALIZED:
        try:
            init_telemetry_table(settings.db_path)
            _TELEMETRY_INITIALIZED = True
        except Exception:
            pass


def _build_payload(record: logging.LogRecord) -> dict[str, Any]:
    emp_id = getattr(record, "employee_id", None) or "SYSTEM"
    payload: dict[str, Any] = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "employee_id": str(emp_id).upper(),
        "level": record.levelname,
        "logger": record.name,
        "message": record.getMessage(),
    }
    for key in STRUCTURED_FIELDS:
        if key == "employee_id":
            continue
        if hasattr(record, key):
            val = getattr(record, key)
            if val is not None:
                payload[key] = val
    if record.exc_info:
        formatter = logging.Formatter()
        payload["exception"] = formatter.formatException(record.exc_info)
    return payload


class JsonFormatter(logging.Formatter):
    """Formats log records as single-line JSON with ``employee_id`` prominently included."""

    def format(self, record: logging.LogRecord) -> str:
        return json.dumps(_build_payload(record), default=str)


class SQLiteTelemetryHandler(logging.Handler):
    """Persists structured log records directly into the SQLite telemetry_events table."""

    def emit(self, record: logging.LogRecord) -> None:
        try:
            _ensure_telemetry_ready()
            payload = _build_payload(record)
            insert_telemetry_event(payload, db_path=settings.db_path)
        except Exception:
            pass


def get_daily_log_file(log_dir: Path, date_str: str | None = None) -> Path:
    day = date_str or datetime.now(timezone.utc).strftime("%Y-%m-%d")
    log_dir.mkdir(parents=True, exist_ok=True)
    return log_dir / f"it_ops_assistant_{day}.log"


def get_logger(name: str, log_dir: Path, level: str = "INFO") -> logging.Logger:
    """Creates or retrieves a structured logger writing to stdout, SQLite telemetry, and daily file."""
    logger = logging.getLogger(name)
    numeric_level = getattr(logging, level.upper(), logging.INFO)
    logger.setLevel(numeric_level)
    logger.propagate = False

    formatter = JsonFormatter()

    has_stream = any(
        isinstance(h, logging.StreamHandler) and not isinstance(h, logging.FileHandler)
        for h in logger.handlers
    )
    if not has_stream:
        stream_handler = logging.StreamHandler(sys.stdout)
        stream_handler.setFormatter(formatter)
        logger.addHandler(stream_handler)

    has_sqlite = any(isinstance(h, SQLiteTelemetryHandler) for h in logger.handlers)
    if not has_sqlite:
        logger.addHandler(SQLiteTelemetryHandler())

    # Secondary daily file handler (kept for local debugging & log export)
    daily_file = get_daily_log_file(log_dir)
    target_resolved = str(daily_file.resolve())
    matching_file_handlers = [
        h for h in logger.handlers
        if isinstance(h, logging.FileHandler) and getattr(h, "baseFilename", "") == target_resolved
    ]
    if not matching_file_handlers:
        for h in list(logger.handlers):
            if isinstance(h, logging.FileHandler):
                logger.removeHandler(h)
                try:
                    h.close()
                except Exception:
                    pass
        try:
            file_handler = logging.FileHandler(daily_file, encoding="utf-8")
            file_handler.setFormatter(formatter)
            logger.addHandler(file_handler)
        except Exception:
            pass

    return logger


def read_daily_logs(
    log_dir: Path,
    date_str: str | None = None,
    employee_id_filter: str | None = None,
    employee_ids: list[str] | None = None,
    limit: int = 500,
) -> str:
    """Reads structured telemetry JSONL from SQLite first, falling back to daily log files."""
    _ensure_telemetry_ready()
    filter_ids = list(employee_ids or [])
    if employee_id_filter and employee_id_filter.strip():
        filter_ids = [employee_id_filter.strip().upper()]

    rows = query_telemetry_jsonl(
        date_str=date_str,
        employee_ids=filter_ids or None,
        limit=limit,
        db_path=settings.db_path,
    )
    if rows:
        return "\n".join(rows)

    # Graceful fallback to flat log file if SQLite has no matching entries yet
    path = get_daily_log_file(log_dir, date_str=date_str)
    if not path.exists():
        day_label = date_str or "all recent dates"
        return f"No telemetry events found for {day_label}."
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    if filter_ids:
        needles = {eid.upper() for eid in filter_ids}
        matched = [ln for ln in lines if any(n in ln.upper() for n in needles)]
        return "\n".join(matched) if matched else f"No log entries matching {sorted(needles)}."
    return "\n".join(lines[-limit:])