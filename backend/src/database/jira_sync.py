"""Atomic SQLite sync handler for inbound Jira Cloud webhooks."""

from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from src.config.config import settings
from src.database.connection import get_connection

_STATUS_MAP: dict[str, str] = {
    "to do": "Open",
    "open": "Open",
    "backlog": "Open",
    "new": "Open",
    "in progress": "In Progress",
    "in review": "In Progress",
    "waiting for support": "In Progress",
    "done": "Done",
    "closed": "Done",
    "resolved": "Done",
}

_PRIORITY_MAP: dict[str, str] = {
    "highest": "Critical",
    "critical": "Critical",
    "high": "High",
    "medium": "Medium",
    "low": "Low",
    "lowest": "Low",
}


def normalize_jira_status(raw_status: str | None) -> str | None:
    if not raw_status:
        return None
    return _STATUS_MAP.get(raw_status.strip().lower())


def normalize_jira_priority(raw_priority: str | None) -> str | None:
    if not raw_priority:
        return None
    return _PRIORITY_MAP.get(raw_priority.strip().lower())


def _resolve_employee_id_by_jira(
    conn: Any,
    account_id: str | None,
    email: str | None,
) -> str | None:
    if account_id:
        row = conn.execute(
            "SELECT employee_id FROM employees WHERE jira_account_id = ? LIMIT 1",
            (account_id.strip(),),
        ).fetchone()
        if row:
            return str(row["employee_id"])
    if email:
        row = conn.execute(
            "SELECT employee_id FROM employees WHERE LOWER(email) = LOWER(?) LIMIT 1",
            (email.strip(),),
        ).fetchone()
        if row:
            return str(row["employee_id"])
    return None


def apply_jira_webhook_atomic(
    *,
    jira_issue_key: str,
    raw_status: str | None = None,
    raw_priority: str | None = None,
    assignee_account_id: str | None = None,
    assignee_email: str | None = None,
    assignee_unassigned: bool = False,
    db_path: Path = settings.db_path,
) -> dict[str, Any]:
    """Atomically applies an inbound Jira webhook update to SQLite.

    Uses ``BEGIN IMMEDIATE`` so concurrent webhook deliveries or batch workers
    cannot read-modify-write the same ticket simultaneously.
    """
    clean_key = (jira_issue_key or "").strip().upper()
    if not clean_key:
        return {"updated": False, "reason": "missing_jira_issue_key"}

    now_iso = datetime.now(timezone.utc).isoformat()
    mapped_status = normalize_jira_status(raw_status)
    mapped_priority = normalize_jira_priority(raw_priority)

    with get_connection(db_path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        try:
            row = conn.execute(
                """
                SELECT ticket_id, status, priority, assigned_to
                FROM tickets
                WHERE UPPER(jira_issue_key) = ? OR UPPER(ticket_id) = ?
                LIMIT 1
                """,
                (clean_key, clean_key),
            ).fetchone()

            if not row:
                conn.rollback()
                return {"updated": False, "ignored": True, "reason": "ticket_not_found", "jira_issue_key": clean_key}

            ticket_id = str(row["ticket_id"])
            current_status = row["status"]
            current_priority = row["priority"]
            current_assignee = row["assigned_to"]

            updates: dict[str, Any] = {}
            if mapped_status and mapped_status != current_status:
                updates["status"] = mapped_status
            if mapped_priority and mapped_priority != current_priority:
                updates["priority"] = mapped_priority

            if assignee_unassigned:
                if current_assignee is not None:
                    updates["assigned_to"] = None
            elif assignee_account_id or assignee_email:
                resolved_emp = _resolve_employee_id_by_jira(conn, assignee_account_id, assignee_email)
                if resolved_emp and resolved_emp != current_assignee:
                    updates["assigned_to"] = resolved_emp

            if not updates:
                conn.rollback()
                return {
                    "updated": False,
                    "ignored": True,
                    "reason": "no_changes",
                    "ticket_id": ticket_id,
                    "jira_issue_key": clean_key,
                }

            updates["updated_at"] = now_iso
            set_sql = ", ".join(f"{col} = ?" for col in updates.keys())
            params = [*updates.values(), ticket_id]
            conn.execute(f"UPDATE tickets SET {set_sql} WHERE ticket_id = ?", params)
            conn.commit()

            return {
                "updated": True,
                "ticket_id": ticket_id,
                "jira_issue_key": clean_key,
                "changes": {k: v for k, v in updates.items() if k != "updated_at"},
            }
        except Exception:
            conn.rollback()
            raise