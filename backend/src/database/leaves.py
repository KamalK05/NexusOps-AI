"""Leave balance ledger and atomic deduction helpers."""

from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from src.config.config import settings
from src.database.connection import get_connection

POLICY_ALLOCATIONS: dict[str, float] = {
    "PL": 18.0,   # Privilege / Earned Leave
    "CSL": 12.0,  # Casual & Sick Leave
}


def normalize_leave_type(raw_type: str) -> str:
    """Maps human-readable leave names to policy codes ('CSL' or 'PL')."""
    t = (raw_type or "").strip().lower()
    if any(k in t for k in ("privilege", "earned", "annual", "pl", "el")):
        return "PL"
    return "CSL"


def count_business_days(start_date_str: str, end_date_str: str) -> float:
    """Counts Mon-Fri working days inclusively between two YYYY-MM-DD dates."""
    start = date.fromisoformat(start_date_str.strip())
    end = date.fromisoformat(end_date_str.strip())
    if end < start:
        raise ValueError("end_date cannot be earlier than start_date")
    days = 0
    curr = start
    while curr <= end:
        if curr.weekday() < 5:
            days += 1
        curr += timedelta(days=1)
    return float(max(days, 1))


def get_leave_balances(
    employee_id: str,
    year: int | None = None,
    db_path: Path = settings.db_path,
) -> list[dict[str, Any]]:
    """Returns allocated, used, and remaining leave balances for an employee and year."""
    emp = employee_id.strip().upper()
    yr = year or datetime.now(timezone.utc).year
    with get_connection(db_path) as conn:
        rows = conn.execute(
            """
            SELECT employee_id, year, leave_type, allocated_days, used_days,
                   (allocated_days - used_days) AS remaining_days
            FROM leave_balances
            WHERE UPPER(employee_id) = ? AND year = ?
            ORDER BY leave_type
            """,
            (emp, yr),
        ).fetchall()
        if not rows:
            # Lazily initialize if a new year or employee wasn't seeded yet
            conn.executemany(
                """
                INSERT OR IGNORE INTO leave_balances (
                    employee_id, year, leave_type, allocated_days, used_days
                ) VALUES (?, ?, ?, ?, 0.0)
                """,
                [(emp, yr, code, alloc) for code, alloc in POLICY_ALLOCATIONS.items()],
            )
            rows = conn.execute(
                """
                SELECT employee_id, year, leave_type, allocated_days, used_days,
                       (allocated_days - used_days) AS remaining_days
                FROM leave_balances
                WHERE UPPER(employee_id) = ? AND year = ?
                ORDER BY leave_type
                """,
                (emp, yr),
            ).fetchall()
        return [dict(r) for r in rows]


def deduct_leave_atomic(
    employee_id: str,
    leave_type: str,
    start_date: str,
    end_date: str,
    approval_id: str,
    reason: str = "",
    db_path: Path = settings.db_path,
) -> dict[str, Any]:
    """Atomically deducts approved leave days. Idempotent on approval_id."""
    emp = employee_id.strip().upper()
    code = normalize_leave_type(leave_type)
    days = count_business_days(start_date, end_date)
    yr = date.fromisoformat(start_date.strip()).year
    now_iso = datetime.now(timezone.utc).isoformat()

    with get_connection(db_path) as conn:
        # Idempotency check
        existing_tx = conn.execute(
            "SELECT tx_id, days_delta FROM leave_transactions WHERE approval_id = ?",
            (approval_id,),
        ).fetchone()
        if existing_tx:
            bal = conn.execute(
                """
                SELECT allocated_days, used_days, (allocated_days - used_days) AS remaining_days
                FROM leave_balances
                WHERE UPPER(employee_id) = ? AND year = ? AND leave_type = ?
                """,
                (emp, yr, code),
            ).fetchone()
            return {
                "deducted": False,
                "already_processed": True,
                "leave_type": code,
                "days": days,
                "year": yr,
                "remaining_days": float(bal["remaining_days"]) if bal else 0.0,
            }

        # Ensure balance row exists
        alloc = POLICY_ALLOCATIONS.get(code, 12.0)
        conn.execute(
            """
            INSERT OR IGNORE INTO leave_balances (
                employee_id, year, leave_type, allocated_days, used_days
            ) VALUES (?, ?, ?, ?, 0.0)
            """,
            (emp, yr, code, alloc),
        )

        bal = conn.execute(
            """
            SELECT allocated_days, used_days, (allocated_days - used_days) AS remaining_days
            FROM leave_balances
            WHERE UPPER(employee_id) = ? AND year = ? AND leave_type = ?
            """,
            (emp, yr, code),
        ).fetchone()
        remaining = float(bal["remaining_days"])
        if remaining < days:
            return {
                "deducted": False,
                "insufficient_balance": True,
                "leave_type": code,
                "days_requested": days,
                "remaining_days": remaining,
                "year": yr,
            }

        conn.execute(
            """
            INSERT INTO leave_transactions (
                employee_id, year, leave_type, days_delta, approval_id, reason, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (emp, yr, code, -days, approval_id, reason or f"Approved leave {start_date} to {end_date}", now_iso),
        )
        conn.execute(
            """
            UPDATE leave_balances
            SET used_days = used_days + ?
            WHERE UPPER(employee_id) = ? AND year = ? AND leave_type = ?
            """,
            (days, emp, yr, code),
        )

        return {
            "deducted": True,
            "already_processed": False,
            "leave_type": code,
            "days": days,
            "year": yr,
            "remaining_days": round(remaining - days, 2),
        }

import json


def find_overlapping_leave_request(
    employee_id: str,
    start_date: str,
    end_date: str,
    db_path: Path = settings.db_path,
) -> dict[str, Any] | None:
    """Returns an existing PENDING or APPROVED leave request that overlaps [start_date, end_date]."""
    emp = employee_id.strip().upper()
    with get_connection(db_path) as conn:
        rows = conn.execute(
            """
            SELECT approval_id, status, title, payload_json
            FROM pending_approvals
            WHERE UPPER(requester_id) = ?
              AND request_type = 'LEAVE_REQUEST'
              AND status IN ('PENDING', 'APPROVED')
            """,
            (emp,),
        ).fetchall()

    for r in rows:
        try:
            payload = json.loads(r["payload_json"] or "{}")
        except json.JSONDecodeError:
            continue
        ex_start = payload.get("start_date")
        ex_end = payload.get("end_date")
        if ex_start and ex_end and ex_start <= end_date and ex_end >= start_date:
            return {
                "approval_id": r["approval_id"],
                "status": r["status"],
                "title": r["title"],
                "start_date": ex_start,
                "end_date": ex_end,
            }
    return None


def get_pending_leave_days(
    employee_id: str,
    year: int,
    leave_type: str,
    db_path: Path = settings.db_path,
) -> float:
    """Sums working days across all existing PENDING leave requests for (employee_id, year, leave_type)."""
    emp = employee_id.strip().upper()
    code = normalize_leave_type(leave_type)
    total = 0.0

    with get_connection(db_path) as conn:
        rows = conn.execute(
            """
            SELECT payload_json
            FROM pending_approvals
            WHERE UPPER(requester_id) = ?
              AND request_type = 'LEAVE_REQUEST'
              AND status = 'PENDING'
            """,
            (emp,),
        ).fetchall()

    for r in rows:
        try:
            payload = json.loads(r["payload_json"] or "{}")
        except json.JSONDecodeError:
            continue
        p_type = normalize_leave_type(payload.get("leave_type") or "")
        p_start = payload.get("start_date")
        p_end = payload.get("end_date")
        if p_type != code or not p_start or not p_end:
            continue
        try:
            p_year = date.fromisoformat(str(p_start).strip()).year
        except ValueError:
            continue
        if p_year != year:
            continue
        days = payload.get("working_days")
        if days is None:
            days = count_business_days(p_start, p_end)
        total += float(days)

    return round(total, 2)