"""Employee directory, reporting hierarchy, and support-agent workload queries."""

from pathlib import Path
from typing import Any

from src.config.config import settings
from src.database.connection import get_connection


def get_employee(employee_id: str, db_path: Path = settings.db_path) -> dict[str, Any] | None:
    """Retrieves full employee directory details (without password_hash) from SQLite."""
    if not employee_id:
        return None
    with get_connection(db_path) as conn:
        row = conn.execute(
            """
            SELECT employee_id, full_name, email, phone_number, address,
                   department, role_title, location,
                   is_support_agent, is_working_today, jira_account_id, gender, is_admin
            FROM employees WHERE UPPER(employee_id) = ?
            """,
            (employee_id.strip().upper(),),
        ).fetchone()
        return dict(row) if row else None


def get_employee_for_auth(employee_id: str, db_path: Path = settings.db_path) -> dict[str, Any] | None:
    """Retrieves employee details including password_hash strictly for login verification."""
    if not employee_id:
        return None
    with get_connection(db_path) as conn:
        row = conn.execute(
            """
            SELECT employee_id, full_name, email, phone_number, address,
                   department, role_title, location,
                   is_support_agent, is_working_today, jira_account_id, gender, is_admin, password_hash
            FROM employees WHERE UPPER(employee_id) = ?
            """,
            (employee_id.strip().upper(),),
        ).fetchone()
        return dict(row) if row else None


def get_manager_id(
    employee_id: str,
    relationship_type: str = "PRIMARY",
    db_path: Path = settings.db_path,
) -> str | None:
    """Returns the active manager's employee_id for a given employee."""
    with get_connection(db_path) as conn:
        row = conn.execute(
            """
            SELECT manager_id
            FROM employee_reporting
            WHERE UPPER(employee_id) = ?
              AND UPPER(relationship_type) = ?
              AND is_active = 1
            LIMIT 1
            """,
            (employee_id.strip().upper(), relationship_type.strip().upper()),
        ).fetchone()
        return row["manager_id"] if row else None


def get_team_employee_ids(
    manager_id: str,
    include_self: bool = True,
    db_path: Path = settings.db_path,
) -> list[str]:
    """Returns all active employee IDs reporting to manager_id (optionally including self)."""
    mgr = manager_id.strip().upper()
    with get_connection(db_path) as conn:
        rows = conn.execute(
            """
            SELECT employee_id
            FROM employee_reporting
            WHERE UPPER(manager_id) = ? AND is_active = 1
            ORDER BY employee_id
            """,
            (mgr,),
        ).fetchall()
        ids = [r["employee_id"] for r in rows]
    if include_self and mgr not in ids:
        ids.insert(0, mgr)
    return ids


def list_employees(db_path: Path = settings.db_path) -> list[dict[str, Any]]:
    """Lists all employees in the directory along with their active ticket counts."""
    with get_connection(db_path) as conn:
        rows = conn.execute(
            """
            SELECT e.employee_id, e.full_name, e.email, e.phone_number, e.address,
                   e.department, e.role_title, e.location,
                   e.is_support_agent, e.is_working_today, e.jira_account_id, e.gender, e.is_admin,
                   COUNT(t.ticket_id) AS active_ticket_count
            FROM employees e
            LEFT JOIN tickets t
              ON e.employee_id = t.assigned_to AND t.status IN ('Open', 'In Progress')
            GROUP BY e.employee_id
            ORDER BY e.employee_id
            """
        ).fetchall()
        return [dict(r) for r in rows]


def get_support_agents_with_workload(support_team: str, db_path: Path = settings.db_path) -> list[dict[str, Any]]:
    """Fetches eligible support specialists for a department ordered by lowest active workload."""
    team = support_team.strip().upper()
    with get_connection(db_path) as conn:
        rows = conn.execute(
            """
            SELECT e.employee_id, e.full_name, e.email, e.phone_number, e.address,
                   e.department, e.role_title, e.location,
                   e.is_support_agent, e.is_working_today, e.jira_account_id, e.gender,
                   COUNT(t.ticket_id) AS active_ticket_count
            FROM employees e
            LEFT JOIN tickets t
              ON e.employee_id = t.assigned_to AND t.status IN ('Open', 'In Progress')
            WHERE UPPER(e.department) = ? AND e.is_support_agent = 1
            GROUP BY e.employee_id
            ORDER BY active_ticket_count ASC, e.employee_id ASC
            """,
            (team,),
        ).fetchall()
        return [dict(r) for r in rows]