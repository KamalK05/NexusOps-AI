"""Shared SQLite connection factory, constants, and helpers."""

import sqlite3
from contextlib import contextmanager
from pathlib import Path

import bcrypt

from src.client.jira_client import build_jira_browse_url
from src.config.config import settings
from src.logging.logger import get_logger

logger = get_logger("it_ops.db", settings.log_dir, settings.log_level)

TEAM_PREFIX_MAP = {
    "IT": "CORPIT",
    "HR": "CORPHR",
}

SLA_HOURS_BY_PRIORITY = {
    "Critical": 2,
    "High": 4,
    "Medium": 24,
    "Low": 48,
}


def hash_default_password() -> str:
    """Hashes settings.default_demo_password with bcrypt for seeded accounts."""
    pw = (settings.default_demo_password or "ChangeMe123!").encode("utf-8")
    return bcrypt.hashpw(pw, bcrypt.gensalt()).decode("utf-8")


def get_jira_ticket_url(ticket_id: str, jira_issue_key: str | None = None) -> str:
    """Returns a JIRA Cloud browse URL when JIRA is enabled, else a local UI Tickets tab link."""
    effective_key = (jira_issue_key or ticket_id or "").strip().upper()
    if settings.jira_enabled and jira_issue_key:
        return build_jira_browse_url(effective_key)
    base = (settings.app_base_url or "").rstrip("/")
    return f"{base}/?tab=tickets&ticket={effective_key}" if base else f"/?tab=tickets&ticket={effective_key}"


@contextmanager
def get_connection(db_path: Path = settings.db_path, immediate: bool = False):
    """Provides a transactional SQLite connection context manager with automatic commit/rollback."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path, timeout=10.0, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    if immediate:
        conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
        conn.commit()
    except Exception as exc:
        conn.rollback()
        logger.error(
            "SQLite transaction rolled back",
            extra={"error": str(exc), "error_type": type(exc).__name__},
            exc_info=True,
        )
        raise
    finally:
        conn.close()