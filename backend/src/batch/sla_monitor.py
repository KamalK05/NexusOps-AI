"""Proactive SLA monitoring and email escalation for Open and In Progress tickets."""

from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from src.client.mail_mcp_client import send_email_sync
from src.config.config import settings
from src.database.db import (
    SLA_HOURS_BY_PRIORITY,
    get_active_tickets_for_sla,
    list_employees,
    mark_sla_notified,
)
from src.logging.logger import get_logger

logger = get_logger("it_ops.sla_monitor", settings.log_dir, settings.log_level)

WARNING_THRESHOLD_RATIO = 0.75


def _parse_iso(ts: str | None) -> datetime | None:
    if not ts:
        return None
    try:
        dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _get_admin_emails(db_path: Path) -> list[str]:
    return [
        e["email"]
        for e in list_employees(db_path=db_path)
        if int(e.get("is_admin", 0)) == 1 and e.get("email")
    ]


def run_sla_check(db_path: Path = settings.db_path) -> dict[str, Any]:
    """Scans active tickets for approaching (75%) or breached (100%) SLAs and sends one-time alerts."""
    now = datetime.now(timezone.utc)
    tickets = get_active_tickets_for_sla(db_path=db_path)
    admin_emails = _get_admin_emails(db_path=db_path)

    warned: list[str] = []
    breached: list[str] = []

    for tk in tickets:
        tid = tk["ticket_id"]
        created_dt = _parse_iso(tk.get("created_at"))
        if not created_dt:
            continue

        priority = str(tk.get("priority") or "Medium").strip().title()
        sla_hours = SLA_HOURS_BY_PRIORITY.get(priority, 24)
        due_dt = _parse_iso(tk.get("sla_due_at")) or (created_dt + timedelta(hours=sla_hours))
        due_iso = due_dt.isoformat()

        total_seconds = max((due_dt - created_dt).total_seconds(), 1.0)
        elapsed_seconds = (now - created_dt).total_seconds()
        ratio = elapsed_seconds / total_seconds

        # 1. Breached SLA (>= 100%)
        if ratio >= 1.0 and not tk.get("sla_breach_sent_at"):
            recipients = set()
            if tk.get("assignee_email"):
                recipients.add(tk["assignee_email"])
            recipients.update(admin_emails)

            subject = f"[NexusOps SLA BREACH] {tid} ({priority}) — Action Required"
            body = (
                f"Alert: Ticket {tid} has breached its {sla_hours}h SLA target.\n\n"
                f"Subject: {tk.get('subject')}\n"
                f"Status: {tk.get('status')}\n"
                f"Assignee: {tk.get('assignee_name') or 'Unassigned'}\n"
                f"Due At (UTC): {due_iso}\n"
                f"Jira Link: {tk.get('jira_url', '')}\n\n"
                f"Please prioritize resolving or escalating this ticket immediately.\n\n"
                f"— NexusOps SLA Monitor"
            )
            for email in recipients:
                send_email_sync(to_email=email, subject=subject, body_text=body)

            mark_sla_notified(tid, level="breach", sla_due_at=due_iso, db_path=db_path)
            breached.append(tid)
            logger.warning(
                "SLA breach alert sent",
                extra={"ticket_id": tid, "priority": priority, "recipients": list(recipients)},
            )

        # 2. Approaching SLA (>= 75% and < 100%)
        elif WARNING_THRESHOLD_RATIO <= ratio < 1.0 and not tk.get("sla_warning_sent_at"):
            target_email = tk.get("assignee_email") or tk.get("creator_email")
            if target_email:
                remaining_mins = max(int((due_dt - now).total_seconds() // 60), 0)
                subject = f"[NexusOps SLA Warning] {tid} ({priority}) — ~{remaining_mins}m Left"
                body = (
                    f"Heads up: Ticket {tid} has reached {int(ratio * 100)}% of its {sla_hours}h SLA.\n\n"
                    f"Subject: {tk.get('subject')}\n"
                    f"Status: {tk.get('status')}\n"
                    f"Due At (UTC): {due_iso}\n"
                    f"Jira Link: {tk.get('jira_url', '')}\n\n"
                    f"— NexusOps SLA Monitor"
                )
                send_email_sync(to_email=target_email, subject=subject, body_text=body)

            mark_sla_notified(tid, level="warning", sla_due_at=due_iso, db_path=db_path)
            warned.append(tid)
            logger.info("SLA warning alert sent", extra={"ticket_id": tid, "priority": priority})

    return {
        "checked_count": len(tickets),
        "warned": warned,
        "breached": breached,
    }