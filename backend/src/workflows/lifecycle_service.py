"""Onboarding & Offboarding orchestrator fanning out parallel IT/HR tickets and mail-mcp emails."""

from pathlib import Path
from typing import Any

from src.client.mail_mcp_client import send_email_sync
from src.config.config import settings
from src.database.db import create_ticket_record, get_employee

ONBOARDING_TASKS = [
    ("IT", "Hardware Provisioning", "High", "Provision laptop & peripherals", "Prepare laptop, charger, and accessories for new hire."),
    ("IT", "Access & Accounts", "High", "Setup email, VPN, SSO & Jira access", "Create corporate accounts and grant role-based access."),
    ("HR", "Onboarding", "Medium", "Schedule HR induction & policy briefing", "Complete orientation, ID badge, and handbook acknowledgement."),
    ("HR", "Payroll", "Medium", "Configure payroll & benefits enrollment", "Verify bank details, tax forms, and insurance enrollment."),
]

OFFBOARDING_TASKS = [
    ("IT", "Access Revocation", "Critical", "Revoke SSO, VPN, GitHub & email access", "Disable all corporate credentials effective on last working day."),
    ("IT", "Asset Recovery", "High", "Collect laptop & company hardware", "Schedule device return and perform secure wipe."),
    ("HR", "Offboarding", "Medium", "Conduct exit interview & clearance", "Complete exit checklist and collect ID badge."),
    ("HR", "Payroll", "Medium", "Process full & final settlement", "Calculate final payout, leave encashment, and relieving letter."),
]


def run_lifecycle_workflow(
    action: str,  # "ONBOARDING" or "OFFBOARDING"
    employee_id: str,
    effective_date: str,
    triggered_by: str,
    notes: str = "",
    db_path: Path = settings.db_path,
) -> dict[str, Any]:
    """Fans out parallel CORPIT- and CORPHR- tickets and sends a lifecycle email via mail-mcp."""
    norm_action = action.strip().upper()
    if norm_action not in ("ONBOARDING", "OFFBOARDING"):
        raise ValueError("action must be 'ONBOARDING' or 'OFFBOARDING'.")

    emp_id = employee_id.strip().upper()
    emp = get_employee(emp_id, db_path=db_path)
    if not emp:
        raise ValueError(f"Employee '{emp_id}' not found in directory.")

    tasks = ONBOARDING_TASKS if norm_action == "ONBOARDING" else OFFBOARDING_TASKS
    created_tickets: list[dict[str, Any]] = []

    for team, category, priority, title, desc in tasks:
        subject = f"[{norm_action.title()}] {emp['full_name']} ({emp_id}) — {title}"
        description = (
            f"{desc}\n\n"
            f"Employee: {emp['full_name']} ({emp_id})\n"
            f"Department: {emp.get('department', 'N/A')}\n"
            f"Effective Date: {effective_date}\n"
            f"Triggered By: {triggered_by}\n"
            + (f"Notes: {notes}\n" if notes else "")
        )
        tk = create_ticket_record(
            employee_id=emp_id,
            support_team=team,
            category=category,
            priority=priority,
            subject=subject,
            description=description,
            db_path=db_path,
        )
        created_tickets.append(tk)

    email_sent = False
    if emp.get("email"):
        ticket_lines = "\n".join(
            f"- {t['ticket_id']} ({t['support_team']}): {t['subject']}" for t in created_tickets
        )
        if norm_action == "ONBOARDING":
            subj = f"[NexusOps] Welcome Aboard, {emp['full_name']}! (Start: {effective_date})"
            body = (
                f"Hi {emp['full_name']},\n\n"
                f"Welcome to the team! We've kicked off your onboarding checklist for {effective_date}.\n\n"
                f"Created Tasks:\n{ticket_lines}\n\n"
                f"— NexusOps HR & IT Operations"
            )
        else:
            subj = f"[NexusOps] Offboarding Checklist Initiated ({effective_date})"
            body = (
                f"Hi {emp['full_name']},\n\n"
                f"Your offboarding checklist has been initiated for {effective_date}.\n\n"
                f"Created Tasks:\n{ticket_lines}\n\n"
                f"— NexusOps HR & IT Operations"
            )
        res = send_email_sync(to_email=emp["email"], subject=subj, body_text=body)
        email_sent = bool(isinstance(res, dict) and res.get("sent"))

    return {
        "action": norm_action,
        "employee_id": emp_id,
        "effective_date": effective_date,
        "tickets_created": [t["ticket_id"] for t in created_tickets],
        "ticket_count": len(created_tickets),
        "email_sent": email_sent,
    }