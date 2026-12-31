"""Atomic SQLite sync handler for inbound Jira Cloud webhooks."""

import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from src.config.config import settings
from src.database.notifications import notify_users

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

    Uses a dedicated autocommit connection (isolation_level=None) with
    ``BEGIN IMMEDIATE`` so concurrent webhook deliveries or batch workers
    cannot race or collide with get_connection()'s transaction wrapper.
    """
    clean_key = (jira_issue_key or "").strip().upper()
    if not clean_key:
        return {"updated": False, "reason": "missing_jira_issue_key"}

    now_iso = datetime.now(timezone.utc).isoformat()
    mapped_status = normalize_jira_status(raw_status)
    mapped_priority = normalize_jira_priority(raw_priority)

    conn = sqlite3.connect(str(db_path), timeout=5.0, isolation_level=None)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA busy_timeout=5000;")
        conn.execute("BEGIN IMMEDIATE")

        row = conn.execute(
            """
            SELECT ticket_id, employee_id, support_team, status, priority, assigned_to
            FROM tickets
            WHERE UPPER(jira_issue_key) = ? OR UPPER(ticket_id) = ?
            LIMIT 1
            """,
            (clean_key, clean_key),
        ).fetchone()

        if not row:
            conn.execute("ROLLBACK")
            return {
                "updated": False,
                "ignored": True,
                "reason": "ticket_not_found",
                "jira_issue_key": clean_key,
            }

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
            conn.execute("ROLLBACK")
            return {
                "updated": False,
                "ignored": True,
                "reason": "no_changes",
                "ticket_id": ticket_id,
                "jira_issue_key": clean_key,
            }

        set_sql = ", ".join(f"{col} = ?" for col in updates.keys())
        params = [*updates.values(), ticket_id]
        conn.execute(f"UPDATE tickets SET {set_sql} WHERE ticket_id = ?", params)
        conn.execute("COMMIT")

        try:
            if "assigned_to" in updates and updates["assigned_to"]:
                recipients = [updates["assigned_to"], "ADMIN001"]
                if row["support_team"] == "IT":
                    recipients.append("ITMGR01")
                elif row["support_team"] == "HR":
                    recipients.append("HRMGR01")
                notify_users(
                    recipient_ids=recipients,
                    event_type="ticket_assigned",
                    title=f"Ticket Assigned: {ticket_id}",
                    message=f"{ticket_id} was assigned to {updates['assigned_to']} via Jira.",
                    entity_type="ticket",
                    entity_id=ticket_id,
                    db_path=db_path,
                )
            if "status" in updates:
                notify_users(
                    recipient_ids=[row["employee_id"], updates.get("assigned_to", current_assignee)],
                    event_type="ticket_moved",
                    title=f"Ticket Updated: {ticket_id}",
                    message=f"{ticket_id} moved to {updates['status']} via Jira.",
                    entity_type="ticket",
                    entity_id=ticket_id,
                    db_path=db_path,
                )
        except Exception:
            pass

        return {
            "updated": True,
            "ticket_id": ticket_id,
            "jira_issue_key": clean_key,
            "changes": updates,
        }
    except Exception:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()