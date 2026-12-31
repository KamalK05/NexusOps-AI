"""Support ticket CRUD, JIRA sync, SLA tracking, and in-app notifications."""

import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from src.config.config import settings
from src.database.connection import (
    SLA_HOURS_BY_PRIORITY,
    TEAM_PREFIX_MAP,
    get_connection,
    get_jira_ticket_url,
)
from src.database.notifications import notify_users


def lookup_tickets(
    employee_id: str | None = None,
    assigned_to: str | None = None,
    ticket_id: str | None = None,
    support_team: str | None = None,
    status: str | None = None,
    unassigned_only: bool = False,
    db_path: Path = settings.db_path,
) -> list[dict[str, Any]]:
    """Queries support tickets from SQLite filtered by ticket ID, assignee, requester, or team."""
    clauses = []
    params: list[Any] = []
    if ticket_id:
        clean_tid = ticket_id.strip().upper()
        clauses.append("(UPPER(t.ticket_id) = ? OR UPPER(COALESCE(t.jira_issue_key, '')) = ?)")
        params.extend([clean_tid, clean_tid])
    elif assigned_to:
        clauses.append("UPPER(COALESCE(t.assigned_to, '')) = ?")
        params.append(assigned_to.strip().upper())
    elif employee_id:
        clauses.append("UPPER(t.employee_id) = ?")
        params.append(employee_id.strip().upper())

    if support_team:
        clauses.append("UPPER(t.support_team) = ?")
        params.append(support_team.strip().upper())
    if status and status.strip().lower() != "all":
        clauses.append("UPPER(t.status) = ?")
        params.append(status.strip().upper())
    if unassigned_only:
        clauses.append("t.assigned_to IS NULL AND UPPER(t.status) = 'OPEN'")

    where_sql = ("WHERE " + " AND ".join(clauses)) if clauses else ""
    sql = f"""
        SELECT t.ticket_id, t.employee_id, t.support_team, t.category, t.priority, t.subject,
               t.description, t.status, t.assigned_to, a.full_name AS assignee_name,
               t.assignment_reason, t.created_at, t.jira_issue_key,
               t.sla_due_at, t.sla_warning_sent_at, t.sla_breach_sent_at
        FROM tickets t
        LEFT JOIN employees a ON t.assigned_to = a.employee_id
        {where_sql}
        ORDER BY t.created_at DESC
    """
    with get_connection(db_path) as conn:
        rows = conn.execute(sql, params).fetchall()
        results: list[dict[str, Any]] = []
        for r in rows:
            item = dict(r)
            item["jira_url"] = get_jira_ticket_url(item["ticket_id"], item.get("jira_issue_key"))
            results.append(item)
        return results


def find_duplicate_ticket(
    employee_id: str,
    support_team: str,
    category: str,
    subject: str,
    db_path: Path = settings.db_path,
) -> dict[str, Any] | None:
    """Checks whether an active ticket with a similar subject already exists for the employee."""
    normalized_subject = subject.strip().lower()
    with get_connection(db_path) as conn:
        rows = conn.execute(
            """
            SELECT ticket_id, employee_id, support_team, category, priority, subject,
                   status, assigned_to, created_at, jira_issue_key
            FROM tickets
            WHERE UPPER(employee_id) = ?
              AND UPPER(support_team) = UPPER(?)
              AND LOWER(category) = LOWER(?)
              AND status IN ('Open', 'In Progress')
            """,
            (employee_id.strip().upper(), support_team.strip(), category.strip()),
        ).fetchall()
        for r in rows:
            existing_subj = r["subject"].lower()
            if normalized_subject in existing_subj or existing_subj in normalized_subject:
                item = dict(r)
                item["jira_url"] = get_jira_ticket_url(item["ticket_id"], item.get("jira_issue_key"))
                return item
    return None


def _next_ticket_id(conn: sqlite3.Connection, support_team: str) -> str:
    team = support_team.strip().upper()
    prefix = TEAM_PREFIX_MAP.get(team)
    if not prefix:
        raise ValueError(f"Unsupported support_team '{support_team}'. Must be 'IT' or 'HR'.")

    rows = conn.execute(
        "SELECT ticket_id FROM tickets WHERE ticket_id LIKE ?",
        (f"{prefix}-%",),
    ).fetchall()
    max_num = 0
    for r in rows:
        try:
            num = int(r["ticket_id"].split("-")[1])
            if num > max_num:
                max_num = num
        except (IndexError, ValueError):
            continue
    return f"{prefix}-{max_num + 1}"


def create_ticket_record(
    employee_id: str,
    support_team: str,
    category: str,
    priority: str,
    subject: str,
    description: str,
    jira_issue_key: str | None = None,
    db_path: Path = settings.db_path,
) -> dict[str, Any]:
    """Inserts a new support ticket into SQLite with CORPIT- or CORPHR- numbering and SLA due time."""
    emp_id = employee_id.strip().upper()
    team = support_team.strip().upper()
    if team not in TEAM_PREFIX_MAP:
        raise ValueError(f"Invalid support_team '{support_team}'. Expected 'IT' or 'HR'.")

    with get_connection(db_path, immediate=True) as conn:
        emp = conn.execute("SELECT employee_id FROM employees WHERE employee_id = ?", (emp_id,)).fetchone()
        if not emp:
            raise ValueError(f"Employee '{emp_id}' does not exist in the employee directory.")

        generated_id = _next_ticket_id(conn, team)
        final_jira_key = (jira_issue_key or generated_id).strip().upper()
        ticket_id = final_jira_key if jira_issue_key else generated_id
        norm_priority = priority.strip().title()
        sla_hours = SLA_HOURS_BY_PRIORITY.get(norm_priority, 24)
        created_dt = datetime.now(timezone.utc)
        created_at = created_dt.isoformat()
        sla_due_at = (created_dt + timedelta(hours=sla_hours)).isoformat()

        record = {
            "ticket_id": ticket_id,
            "employee_id": emp_id,
            "support_team": team,
            "category": category.strip(),
            "priority": norm_priority,
            "subject": subject.strip(),
            "description": description.strip(),
            "status": "Open",
            "assigned_to": None,
            "assignment_reason": "Pending scheduled batch assignment",
            "created_at": created_at,
            "jira_issue_key": final_jira_key,
            "sla_due_at": sla_due_at,
            "jira_url": get_jira_ticket_url(ticket_id, final_jira_key),
        }
        conn.execute(
            """
            INSERT INTO tickets (
                ticket_id, employee_id, support_team, category, priority, subject,
                description, status, assigned_to, assignment_reason, created_at,
                jira_issue_key, sla_due_at
            ) VALUES (
                :ticket_id, :employee_id, :support_team, :category, :priority, :subject,
                :description, :status, :assigned_to, :assignment_reason, :created_at,
                :jira_issue_key, :sla_due_at
            )
            """,
            record,
        )
        return record


def sync_ticket_with_jira_key(
    ticket_id: str,
    jira_issue_key: str,
    db_path: Path = settings.db_path,
) -> dict[str, Any] | None:
    clean_old = ticket_id.strip().upper()
    clean_jira = jira_issue_key.strip().upper()
    if not clean_jira:
        return None
    with get_connection(db_path) as conn:
        conn.execute(
            "UPDATE tickets SET ticket_id = ?, jira_issue_key = ? WHERE UPPER(ticket_id) = ?",
            (clean_jira, clean_jira, clean_old),
        )
    rows = lookup_tickets(ticket_id=clean_jira, db_path=db_path)
    return rows[0] if rows else None


def assign_ticket_to_employee(
    ticket_id: str,
    assignee_id: str,
    reason: str,
    db_path: Path = settings.db_path,
) -> dict[str, Any]:
    clean_tid = ticket_id.strip().upper()
    clean_assignee = assignee_id.strip().upper()
    with get_connection(db_path) as conn:
        row = conn.execute(
            "SELECT ticket_id FROM tickets WHERE UPPER(ticket_id) = ? OR UPPER(COALESCE(jira_issue_key, '')) = ?",
            (clean_tid, clean_tid),
        ).fetchone()
        if not row:
            raise ValueError(f"Ticket '{clean_tid}' not found.")
        conn.execute(
            """
            UPDATE tickets
            SET assigned_to = ?, assignment_reason = ?, status = 'In Progress'
            WHERE UPPER(ticket_id) = ? OR UPPER(COALESCE(jira_issue_key, '')) = ?
            """,
            (clean_assignee, reason.strip(), clean_tid, clean_tid),
        )
    updated = lookup_tickets(ticket_id=clean_tid, db_path=db_path)
    if updated:
        t = updated[0]
        try:
            recipients = [clean_assignee, "ADMIN001"]
            if t.get("support_team") == "IT":
                recipients.append("ITMGR01")
            elif t.get("support_team") == "HR":
                recipients.append("HRMGR01")
            notify_users(
                recipient_ids=recipients,
                event_type="ticket_assigned",
                title=f"Ticket Assigned: {t['ticket_id']}",
                message=f"{t['ticket_id']} was assigned to {t.get('assignee_name') or clean_assignee}.",
                entity_type="ticket",
                entity_id=t["ticket_id"],
                db_path=db_path,
            )
        except Exception:
            pass
    return updated[0] if updated else {}


def mark_ticket_done(
    ticket_id: str,
    reason: str = "Confirmed completed by user",
    db_path: Path = settings.db_path,
) -> dict[str, Any]:
    clean_tid = ticket_id.strip().upper()
    with get_connection(db_path) as conn:
        row = conn.execute(
            "SELECT ticket_id, status FROM tickets WHERE UPPER(ticket_id) = ? OR UPPER(COALESCE(jira_issue_key, '')) = ?",
            (clean_tid, clean_tid),
        ).fetchone()
        if not row:
            raise ValueError(f"Ticket '{clean_tid}' not found.")
        current_status = str(row["status"] or "").strip()
        if current_status.lower() != "in progress":
            raise ValueError(
                f"Ticket '{clean_tid}' is currently '{current_status}'. "
                "A ticket must be in 'In Progress' status before it can be marked as 'Done'."
            )
        conn.execute(
            """
            UPDATE tickets
            SET status = 'Done', assignment_reason = ?
            WHERE UPPER(ticket_id) = ? OR UPPER(COALESCE(jira_issue_key, '')) = ?
            """,
            (reason.strip(), clean_tid, clean_tid),
        )
    updated = lookup_tickets(ticket_id=clean_tid, db_path=db_path)
    if updated:
        t = updated[0]
        try:
            notify_users(
                recipient_ids=[t.get("employee_id"), t.get("assigned_to")],
                event_type="ticket_moved",
                title=f"Ticket Done: {t['ticket_id']}",
                message=f"{t['ticket_id']} has been marked as Done.",
                entity_type="ticket",
                entity_id=t["ticket_id"],
                db_path=db_path,
            )
        except Exception:
            pass
    return updated[0] if updated else {}


def get_active_tickets_for_sla(db_path: Path = settings.db_path) -> list[dict[str, Any]]:
    with get_connection(db_path) as conn:
        rows = conn.execute(
            """
            SELECT t.*, a.full_name AS assignee_name, a.email AS assignee_email,
                   c.full_name AS creator_name, c.email AS creator_email
            FROM tickets t
            LEFT JOIN employees a ON t.assigned_to = a.employee_id
            LEFT JOIN employees c ON t.employee_id = c.employee_id
            WHERE t.status IN ('Open', 'In Progress')
            """
        ).fetchall()
        out: list[dict[str, Any]] = []
        for r in rows:
            item = dict(r)
            item["jira_url"] = get_jira_ticket_url(item["ticket_id"], item.get("jira_issue_key"))
            out.append(item)
        return out


def mark_sla_notified(
    ticket_id: str,
    level: str,
    sla_due_at: str | None = None,
    db_path: Path = settings.db_path,
) -> None:
    now_iso = datetime.now(timezone.utc).isoformat()
    col = "sla_warning_sent_at" if level == "warning" else "sla_breach_sent_at"
    with get_connection(db_path) as conn:
        if sla_due_at:
            conn.execute(
                f"UPDATE tickets SET {col} = ?, sla_due_at = COALESCE(sla_due_at, ?) WHERE UPPER(ticket_id) = ?",
                (now_iso, sla_due_at, ticket_id.strip().upper()),
            )
        else:
            conn.execute(
                f"UPDATE tickets SET {col} = ? WHERE UPPER(ticket_id) = ?",
                (now_iso, ticket_id.strip().upper()),
            )