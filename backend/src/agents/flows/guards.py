"""Email-flow detection, hijack-safe pending-state cleanup, and Mail MCP gate."""

from typing import Any

from langchain_core.messages import AIMessage

from src.agents.helpers import (
    _append_step,
    _estimate_tokens,
    _is_assigned_tickets_request,
    _is_completion_request,
    _is_employee_details_request,
    _is_informational_query,
    _is_pure_policy_query,
)
from src.config.config import settings
from src.tools import is_vague_ticket_request


def detect_email_flow_active(
    state: dict[str, Any],
    all_messages: list[Any],
    latest_text: str,
) -> bool:
    """Returns True when the user is initiating or replying within an active email flow."""
    last_ai_text = next(
        (
            str(m.content)
            for m in reversed(all_messages[:-1])
            if getattr(m, "type", None) == "ai" and m.content
        ),
        "",
    )
    latest_lower = latest_text.lower()
    is_send_email_request = any(
        phrase in latest_lower
        for phrase in ("send an email", "send email", "send a mail", "send mail")
    ) or (
        bool(state.get("pending_email"))
        and ("subject:" in latest_lower or "body:" in latest_lower)
    )
    last_ai_lower = last_ai_text.lower()

    # Do not treat a completed send receipt/summary as an active email confirmation prompt
    is_completed_receipt = (
        "status: email sent" in last_ai_lower
        or "pending actions: none" in last_ai_lower
        or "send another email" in last_ai_lower
    )

    return (
        bool(state.get("pending_email"))
        or is_send_email_request
        or (
            not is_completed_receipt
            and any(
                marker in last_ai_lower
                for marker in (
                    "would you like me to send this email",
                    "provide the subject and body",
                    "provide the email body",
                    "recipient's employee id",
                    "email preview",
                    "here's the email preview",
                )
            )
        )
    )


def clear_stale_pending_states(
    latest_text: str,
    is_post_tool_return: bool,
    is_email_flow_active: bool,
    is_bare_emp_id: bool,
    pending_esc: dict[str, Any],
    pending_comp: dict[str, Any],
    pending_lookup: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """Prevents old pending flows from hijacking unrelated new turns."""
    if is_post_tool_return or (is_email_flow_active and not pending_lookup and not pending_comp):
        pending_esc = {}
        pending_comp = {}
        pending_lookup = {}

    if pending_esc and (
        _is_completion_request(latest_text)
        or _is_assigned_tickets_request(latest_text)
        or _is_employee_details_request(latest_text)
        or _is_pure_policy_query(latest_text)
        or _is_informational_query(latest_text)
    ):
        pending_esc = {}

    if pending_comp and (
        _is_assigned_tickets_request(latest_text)
        or _is_employee_details_request(latest_text)
    ):
        pending_comp = {}

    if pending_lookup and not is_bare_emp_id and (
        _is_completion_request(latest_text)
        or _is_employee_details_request(latest_text)
        or _is_pure_policy_query(latest_text)
        or _is_informational_query(latest_text)
        or is_vague_ticket_request(latest_text)
    ):
        pending_lookup = {}

    return pending_esc, pending_comp, pending_lookup


def handle_mail_disabled_gate(
    *,
    is_post_tool_return: bool,
    is_email_flow_active: bool,
    latest_text: str,
    emp_id: str | None,
    steps: list[dict[str, Any]],
    token_log: list[dict[str, Any]],
) -> dict[str, Any] | None:
    """Blocks email requests early when settings.mail_enabled is False, while preserving drafts."""
    if is_post_tool_return or not is_email_flow_active or settings.mail_enabled:
        return None

    disabled_msg = (
        "Email sending is currently **disabled** (`Mail MCP: Disabled`). "
        "Your draft is preserved—please verify `MAIL_ENABLED=true` in your environment configuration and retry."
    )
    steps = _append_step(steps, "Mail MCP Gate", "Blocked email flow because Mail MCP is disabled", emp_id)
    est_in = _estimate_tokens(latest_text)
    est_out = _estimate_tokens(disabled_msg)
    token_log.append({
        "node": "deterministic_workflow",
        "model": settings.openai_model,
        "prompt_tokens": est_in,
        "completion_tokens": est_out,
        "total_tokens": est_in + est_out,
        "latency_ms": 0.0,
    })
    return {
        "messages": [AIMessage(content=disabled_msg)],
        "token_usage_log": token_log[-30:],
        "flow_steps": steps,
        "last_intent": "mail_disabled",
    }