"""LangChain tool for user-initiated employee-to-employee emails via the mail MCP sidecar."""

import json
import time
from langchain_core.tools import tool
from pydantic import BaseModel, Field

from src.client.mail_mcp_client import send_email_sync
from src.config.config import settings
from src.database.db import get_employee
from src.logging.logger import get_logger

logger = get_logger("it_ops.tools.email", settings.log_dir, settings.log_level)


class SendEmployeeEmailInput(BaseModel):
    sender_employee_id: str = Field(..., description="Verified sender Employee ID such as EMP0001")
    recipient_employee_id: str = Field(..., description="Verified recipient Employee ID such as EMP0002")
    subject: str = Field(..., min_length=2, max_length=160, description="Email subject line")
    body: str = Field(..., min_length=2, max_length=4000, description="Email body / description")


@tool("send_employee_email", args_schema=SendEmployeeEmailInput)
def send_employee_email_tool(
    sender_employee_id: str,
    recipient_employee_id: str,
    subject: str,
    body: str,
) -> str:
    """Sends an email from one verified employee to another via the nexusops-mail-mcp sidecar."""
    t0 = time.perf_counter()
    clean_sender = sender_employee_id.strip().upper()
    clean_recipient = recipient_employee_id.strip().upper()

    logger.info(
        "Tool call started: send_employee_email",
        extra={
            "employee_id": clean_sender,
            "recipient_employee_id": clean_recipient,
            "tool": "send_employee_email",
            "tool_args": {
                "sender_employee_id": clean_sender,
                "recipient_employee_id": clean_recipient,
                "subject": subject,
            },
        },
    )

    try:
        sender = get_employee(clean_sender)
        if not sender or not sender.get("email"):
            return json.dumps({
                "sent": False,
                "skipped": False,
                "retryable": False,
                "reason": "invalid_sender",
                "message": f"Sender Employee ID '{clean_sender}' was not found or has no email on file.",
            })

        recipient = get_employee(clean_recipient)
        if not recipient or not recipient.get("email"):
            return json.dumps({
                "sent": False,
                "skipped": False,
                "retryable": False,
                "reason": "invalid_recipient",
                "message": f"Recipient Employee ID '{clean_recipient}' was not found or has no email on file.",
            })

        formal_body = _format_formal_email_body(body, sender)
        sender_label = f"{sender.get('full_name', clean_sender)} ({clean_sender})"

        result = send_email_sync(
            to_email=recipient["email"],
            subject=subject.strip(),
            body_text=formal_body,
            reply_to=sender["email"],
            on_behalf_of=sender_label,
        )
        if not isinstance(result, dict):
            result = {"sent": False, "skipped": False, "retryable": True, "reason": "invalid_mcp_response"}

        latency_ms = round((time.perf_counter() - t0) * 1000, 2)
        is_sent = bool(result.get("sent")) is True
        is_skipped = bool(result.get("skipped")) is True
        retryable = bool(result.get("retryable", not is_sent and not is_skipped))
        reason = result.get("error") or result.get("reason") or ("ok" if is_sent else "Unknown error")

        logger.info(
            "Tool call completed: send_employee_email",
            extra={
                "employee_id": clean_sender,
                "recipient_employee_id": clean_recipient,
                "tool": "send_employee_email",
                "tool_status": "success" if is_sent else ("skipped" if is_skipped else "failed"),
                "retryable": retryable,
                "latency_ms": latency_ms,
            },
        )

        if is_sent:
            message = f"Email sent to {recipient.get('full_name', clean_recipient)} ({recipient['email']})."
        elif is_skipped:
            message = f"Email skipped ({reason}). Draft kept so you can retry later."
        else:
            retry_hint = "You can retry sending." if retryable else "Check mail configuration."
            message = f"Failed to send email: {reason}. {retry_hint}"

        return json.dumps({
            "sent": is_sent,
            "skipped": is_skipped,
            "retryable": retryable,
            "reason": reason,
            "from_employee": {"employee_id": clean_sender, "name": sender.get("full_name"), "email": sender["email"]},
            "to_employee": {"employee_id": clean_recipient, "name": recipient.get("full_name"), "email": recipient["email"]},
            "subject": subject.strip(),
            "mcp_result": result,
            "message": message,
        })
    except Exception as exc:
        logger.error(
            "Tool call failed: send_employee_email",
            extra={"employee_id": clean_sender, "tool": "send_employee_email", "error": str(exc)},
            exc_info=True,
        )
        return json.dumps({
            "sent": False,
            "skipped": False,
            "retryable": True,
            "reason": str(exc),
            "error": f"Email sending failed: {exc}",
            "message": "Email could not be sent due to an internal error. Draft kept so you can retry.",
        })


def _format_formal_email_body(body: str, sender_profile: dict | None) -> str:
    """Wraps raw message text with a formal greeting and sender signature."""
    clean_body = (body or "").strip()
    sender = sender_profile or {}

    name = (sender.get("full_name") or "").strip()
    designation = (sender.get("role_title") or sender.get("designation") or "").strip()
    phone = (sender.get("phone_number") or "").strip()

    sig_lines = [line for line in (name, designation, phone) if line]
    signature = "\n".join(sig_lines)

    low = clean_body.lower()
    has_greeting = low.startswith(("hello", "hi ", "hi,", "dear "))
    has_signoff = any(m in low for m in ("\nregards,", "\nbest regards,", "\nthanks,", "\nsincerely,"))

    parts: list[str] = []
    if not has_greeting:
        parts.append("Hello,")
    parts.append(clean_body)
    if not has_signoff and signature:
        parts.append("")
        parts.append("Regards,")
        parts.append(signature)

    return "\n".join(parts).strip()