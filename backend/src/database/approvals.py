"""HiTL approval requests persistence."""

import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from src.config.config import settings
from src.database.connection import get_connection


def _next_approval_id(conn: sqlite3.Connection) -> str:
    rows = conn.execute("SELECT approval_id FROM pending_approvals WHERE approval_id LIKE 'APR-%'").fetchall()
    max_num = 0
    for r in rows:
        try:
            num = int(r["approval_id"].split("-")[1])
            if num > max_num:
                max_num = num
        except (IndexError, ValueError):
            continue
    return f"APR-{max_num + 1}"


def create_approval_request(
    requester_id: str,
    approver_id: str,
    request_type: str,
    title: str,
    justification: str,
    payload_json: str = "{}",
    db_path: Path = settings.db_path,
) -> dict[str, Any]:
    req_emp = requester_id.strip().upper()
    app_emp = approver_id.strip().upper()
    created_at = datetime.now(timezone.utc).isoformat()
    with get_connection(db_path, immediate=True) as conn:
        approval_id = _next_approval_id(conn)
        record = {
            "approval_id": approval_id,
            "requester_id": req_emp,
            "approver_id": app_emp,
            "request_type": request_type.strip().upper(),
            "title": title.strip(),
            "justification": justification.strip(),
            "payload_json": payload_json,
            "status": "PENDING",
            "decision_comment": None,
            "created_at": created_at,
            "decided_at": None,
        }
        conn.execute(
            """
            INSERT INTO pending_approvals (
                approval_id, requester_id, approver_id, request_type, title,
                justification, payload_json, status, decision_comment, created_at, decided_at
            ) VALUES (
                :approval_id, :requester_id, :approver_id, :request_type, :title,
                :justification, :payload_json, :status, :decision_comment, :created_at, :decided_at
            )
            """,
            record,
        )
        return record


def list_approvals(
    approver_id: str | None = None,
    requester_id: str | None = None,
    status: str | None = None,
    db_path: Path = settings.db_path,
) -> list[dict[str, Any]]:
    clauses: list[str] = []
    params: list[Any] = []
    if approver_id:
        clauses.append("UPPER(a.approver_id) = ?")
        params.append(approver_id.strip().upper())
    if requester_id:
        clauses.append("UPPER(a.requester_id) = ?")
        params.append(requester_id.strip().upper())
    if status and status.strip().lower() != "all":
        clauses.append("UPPER(a.status) = ?")
        params.append(status.strip().upper())

    where_sql = ("WHERE " + " AND ".join(clauses)) if clauses else ""
    sql = f"""
        SELECT a.*, r.full_name AS requester_name, r.email AS requester_email,
               ap.full_name AS approver_name, ap.email AS approver_email
        FROM pending_approvals a
        LEFT JOIN employees r ON a.requester_id = r.employee_id
        LEFT JOIN employees ap ON a.approver_id = ap.employee_id
        {where_sql}
        ORDER BY a.created_at DESC
    """
    with get_connection(db_path) as conn:
        rows = conn.execute(sql, params).fetchall()
        return [dict(r) for r in rows]


def decide_approval_request(
    approval_id: str,
    approver_id: str,
    decision: str,
    comment: str = "",
    db_path: Path = settings.db_path,
) -> dict[str, Any]:
    clean_id = approval_id.strip().upper()
    clean_approver = approver_id.strip().upper()
    norm_decision = decision.strip().upper()
    if norm_decision not in ("APPROVED", "REJECTED"):
        raise ValueError("Decision must be 'APPROVED' or 'REJECTED'.")

    with get_connection(db_path) as conn:
        row = conn.execute(
            "SELECT * FROM pending_approvals WHERE UPPER(approval_id) = ?",
            (clean_id,),
        ).fetchone()
        if not row:
            raise ValueError(f"Approval request '{clean_id}' not found.")
        if row["status"] != "PENDING":
            raise ValueError(f"Approval request '{clean_id}' is already '{row['status']}'.")
        if row["approver_id"].strip().upper() != clean_approver:
            raise ValueError(f"Employee '{clean_approver}' is not authorized to decide '{clean_id}'.")

        decided_at = datetime.now(timezone.utc).isoformat()
        conn.execute(
            """
            UPDATE pending_approvals
            SET status = ?, decision_comment = ?, decided_at = ?
            WHERE UPPER(approval_id) = ?
            """,
            (norm_decision, comment.strip(), decided_at, clean_id),
        )

    matches = [a for a in list_approvals(db_path=db_path) if a["approval_id"].upper() == clean_id]
    return matches[0]