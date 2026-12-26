"""Read-only operational KPI aggregations with optional team/org scoping."""

from pathlib import Path
from typing import Any

from src.config.config import settings
from src.database.connection import get_connection


def get_ops_analytics(
    support_team: str | None = None,
    allowed_employee_ids: list[str] | None = None,
    db_path: Path = settings.db_path,
) -> dict[str, Any]:
    with get_connection(db_path) as conn:
        # 1. Ticket totals & status
        if support_team:
            t_rows = conn.execute(
                """
                SELECT support_team, status, priority, sla_warning_sent_at, sla_breach_sent_at
                FROM tickets
                WHERE UPPER(support_team) = ?
                """,
                (support_team.strip().upper(),),
            ).fetchall()
        else:
            t_rows = conn.execute(
                "SELECT support_team, status, priority, sla_warning_sent_at, sla_breach_sent_at FROM tickets"
            ).fetchall()

        total_tickets = len(t_rows)
        by_status: dict[str, int] = {"Open": 0, "In Progress": 0, "Done": 0}
        by_team: dict[str, int] = {"IT": 0, "HR": 0}
        by_priority: dict[str, int] = {"Critical": 0, "High": 0, "Medium": 0, "Low": 0}
        sla_warned = 0
        sla_breached = 0

        for r in t_rows:
            st = str(r["status"] or "Open")
            tm = str(r["support_team"] or "IT").upper()
            pr = str(r["priority"] or "Medium").title()
            by_status[st] = by_status.get(st, 0) + 1
            by_team[tm] = by_team.get(tm, 0) + 1
            by_priority[pr] = by_priority.get(pr, 0) + 1
            if r["sla_breach_sent_at"]:
                sla_breached += 1
            elif r["sla_warning_sent_at"]:
                sla_warned += 1

        sla_compliance_pct = (
            round(((total_tickets - sla_breached) / total_tickets) * 100, 1)
            if total_tickets > 0
            else 100.0
        )

        # 2. Approval metrics
        if allowed_employee_ids:
            norm_ids = [eid.strip().upper() for eid in allowed_employee_ids if eid]
            placeholders = ",".join("?" for _ in norm_ids)
            a_rows = conn.execute(
                f"""
                SELECT status FROM pending_approvals
                WHERE UPPER(requester_id) IN ({placeholders})
                   OR UPPER(approver_id) IN ({placeholders})
                """,
                [*norm_ids, *norm_ids],
            ).fetchall()
        else:
            a_rows = conn.execute("SELECT status FROM pending_approvals").fetchall()

        approvals_by_status: dict[str, int] = {"PENDING": 0, "APPROVED": 0, "REJECTED": 0}
        for r in a_rows:
            st = str(r["status"] or "PENDING").upper()
            approvals_by_status[st] = approvals_by_status.get(st, 0) + 1

        # 3. Document polisher metrics
        if allowed_employee_ids:
            norm_ids = [eid.strip().upper() for eid in allowed_employee_ids if eid]
            placeholders = ",".join("?" for _ in norm_ids)
            d_row = conn.execute(
                f"""
                SELECT
                    COUNT(*) AS total_jobs,
                    SUM(CASE WHEN status = 'Completed' THEN 1 ELSE 0 END) AS completed_jobs,
                    AVG(CASE WHEN status = 'Completed' THEN judge_score END) AS avg_judge_score,
                    SUM(CASE WHEN status = 'Completed' AND grounding_verified = 1 THEN 1 ELSE 0 END) AS grounded_jobs
                FROM document_jobs
                WHERE UPPER(COALESCE(employee_id, '')) IN ({placeholders})
                """,
                norm_ids,
            ).fetchone()
        else:
            d_row = conn.execute(
                """
                SELECT
                    COUNT(*) AS total_jobs,
                    SUM(CASE WHEN status = 'Completed' THEN 1 ELSE 0 END) AS completed_jobs,
                    AVG(CASE WHEN status = 'Completed' THEN judge_score END) AS avg_judge_score,
                    SUM(CASE WHEN status = 'Completed' AND grounding_verified = 1 THEN 1 ELSE 0 END) AS grounded_jobs
                FROM document_jobs
                """
            ).fetchone()

        total_docs = int(d_row["total_jobs"] or 0)
        completed_docs = int(d_row["completed_jobs"] or 0)
        grounded_docs = int(d_row["grounded_jobs"] or 0)
        avg_judge = round(float(d_row["avg_judge_score"] or 0.0), 2)

        return {
            "tickets": {
                "total": total_tickets,
                "by_status": by_status,
                "by_team": by_team,
                "by_priority": by_priority,
            },
            "sla": {
                "compliance_pct": sla_compliance_pct,
                "warned": sla_warned,
                "breached": sla_breached,
            },
            "approvals": {
                "total": len(a_rows),
                "by_status": approvals_by_status,
            },
            "documents": {
                "total_jobs": total_docs,
                "completed_jobs": completed_docs,
                "avg_judge_score": avg_judge,
                "grounding_rate_pct": round((grounded_docs / completed_docs) * 100, 1) if completed_docs > 0 else 0.0,
            },
        }