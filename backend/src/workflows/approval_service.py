"""Service layer for HiTL approval chains with mail-mcp and in-app notifications."""

import json
from pathlib import Path
from typing import Any

from src.client.mail_mcp_client import send_email_sync
from src.config.config import settings
from src.database.db import (
    create_approval_request,
    create_ticket_record,
    decide_approval_request,
    deduct_leave_atomic,
    get_employee,
)
from src.database.notifications import notify_users


def submit_approval(
    requester_id: str,
    approver_id: str,
    request_type: str,
    title: str,
    justification: str,
    payload: dict[str, Any] | None = None,
    db_path: Path = settings.db_path,
) -> dict[str, Any]:
    """Creates a PENDING approval, emails the designated approver, and sends in-app notifications."""
    record = create_approval_request(
        requester_id=requester_id,
        approver_id=approver_id,
        request_type=request_type,
        title=title,
        justification=justification,
        payload_json=json.dumps(payload or {}),
        db_path=db_path,
    )
    approver = get_employee(approver_id, db_path=db_path)
    requester = get_employee(requester_id, db_path=db_path)
    if approver and approver.get("email"):
        send_email_sync(
            to_email=approver["email"],
            subject=f"[NexusOps Approval Needed] {record['approval_id']}: {title}",
            body_text=(
                f"Hi {approver.get('full_name', approver_id)},\n\n"
                f"{(requester or {}).get('full_name', requester_id)} ({requester_id}) has requested approval:\n\n"
                f"Approval ID: {record['approval_id']}\n"
                f"Type: {record['request_type']}\n"
                f"Title: {title}\n"
                f"Justification: {justification}\n\n"
                f"Please approve or reject this request in NexusOps.\n\n"
                f"— NexusOps Approval Chain"
            ),
        )

    try:
        notify_users(
            recipient_ids=[approver_id, "ADMIN001"],
            event_type="leave_applied" if request_type == "LEAVE_REQUEST" else "approval_requested",
            title=f"Approval Needed: {record['approval_id']}",
            message=f"{(requester or {}).get('full_name', requester_id)} submitted {title}.",
            entity_type="approval",
            entity_id=record["approval_id"],
            db_path=db_path,
        )
    except Exception:
        pass

    return record


def resolve_approval(
    approval_id: str,
    approver_id: str,
    decision: str,
    comment: str = "",
    db_path: Path = settings.db_path,
) -> dict[str, Any]:
    """Records the decision, auto-deducts leave balances atomically, and notifies the requester."""
    updated = decide_approval_request(
        approval_id=approval_id,
        approver_id=approver_id,
        decision=decision,
        comment=comment,
        db_path=db_path,
    )
    created_ticket = None
    leave_deduction = None

    if updated["status"] == "APPROVED":
        try:
            payload = json.loads(updated.get("payload_json") or "{}")
        except json.JSONDecodeError:
            payload = {}

        if updated["request_type"] == "LEAVE_REQUEST" and payload.get("start_date") and payload.get("end_date"):
            leave_deduction = deduct_leave_atomic(
                employee_id=updated["requester_id"],
                leave_type=payload.get("leave_type", "CSL"),
                start_date=payload["start_date"],
                end_date=payload["end_date"],
                approval_id=updated["approval_id"],
                reason=updated.get("justification", ""),
                db_path=db_path,
            )
            if leave_deduction.get("insufficient_balance"):
                created_ticket = create_ticket_record(
                    employee_id=updated["requester_id"],
                    support_team="HR",
                    category="Leave Exception",
                    priority="Medium",
                    subject=f"[Exception: {updated['approval_id']}] Insufficient {leave_deduction['leave_type']} balance",
                    description=(
                        f"Manager approved {updated['approval_id']}, but remaining balance is "
                        f"{leave_deduction['remaining_days']} day(s) for {leave_deduction['days_requested']} requested."
                    ),
                    db_path=db_path,
                )
        else:
            team = payload.get("support_team", "IT")
            created_ticket = create_ticket_record(
                employee_id=updated["requester_id"],
                support_team=team,
                category=payload.get("category", "Approved Request"),
                priority=payload.get("priority", "Medium"),
                subject=f"[Approved: {updated['approval_id']}] {updated['title']}",
                description=f"Justification: {updated['justification']}\nApproval Comment: {comment or 'Approved'}",
                db_path=db_path,
            )

    if updated.get("requester_email"):
        ticket_line = f"\nTicket Created: {created_ticket['ticket_id']}" if created_ticket else ""
        leave_line = ""
        if leave_deduction:
            if leave_deduction.get("deducted"):
                leave_line = (
                    f"\nLeave Deducted: {leave_deduction['days']} day(s) from "
                    f"{leave_deduction['leave_type']} ({leave_deduction['year']}). "
                    f"Remaining balance: {leave_deduction['remaining_days']} day(s)."
                )
            elif leave_deduction.get("insufficient_balance"):
                leave_line = (
                    f"\nLeave Balance Exception: Requested {leave_deduction['days_requested']} day(s) "
                    f"but only {leave_deduction['remaining_days']} day(s) remain in "
                    f"{leave_deduction['leave_type']}. An HR exception ticket has been opened."
                )

        send_email_sync(
            to_email=updated["requester_email"],
            subject=f"[NexusOps Approval {updated['status']}] {updated['approval_id']}: {updated['title']}",
            body_text=(
                f"Hi {updated.get('requester_name', updated['requester_id'])},\n\n"
                f"Your approval request {updated['approval_id']} has been {updated['status']} "
                f"by {updated.get('approver_name', approver_id)}.\n"
                f"Comment: {comment or 'None'}{leave_line}{ticket_line}\n\n"
                f"— NexusOps Approval Chain"
            ),
        )

    try:
        notify_users(
            recipient_ids=[updated["requester_id"]],
            event_type="leave_decided" if updated["request_type"] == "LEAVE_REQUEST" else "approval_decided",
            title=f"Request {updated['status']}: {updated['approval_id']}",
            message=f"Your request '{updated['title']}' was {updated['status'].lower()} by {updated.get('approver_name', approver_id)}.",
            entity_type="approval",
            entity_id=updated["approval_id"],
            db_path=db_path,
        )
    except Exception:
        pass

    return {
        "approval": updated,
        "created_ticket": created_ticket,
        "leave_deduction": leave_deduction,
    }