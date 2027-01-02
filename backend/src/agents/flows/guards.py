"""Email-flow detection, hijack-safe pending-state cleanup, Mail MCP gate, and RBAC tool guardrails."""

import json
from typing import Any

from langchain_core.messages import AIMessage, ToolMessage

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


def handle_empty_approvals_fast_path(
    *,
    is_post_tool_return: bool,
    all_messages: list[Any],
    emp_id: str | None,
    steps: list[dict[str, Any]],
    token_log: list[dict[str, Any]],
) -> dict[str, Any] | None:
    """Short-circuits empty list_approvals tool returns without an extra LLM call."""
    if not is_post_tool_return or getattr(all_messages[-1], "name", None) != "list_approvals":
        return None

    try:
        approval_payload = json.loads(all_messages[-1].content)
    except (TypeError, json.JSONDecodeError):
        approval_payload = None

    items = (
        approval_payload.get("approvals", approval_payload)
        if isinstance(approval_payload, dict)
        else approval_payload
    )
    if isinstance(items, list) and len(items) == 0:
        steps = _append_step(
            steps,
            "Fast Path",
            "Returned empty approvals summary without extra LLM call",
            emp_id,
        )
        return {
            "messages": [AIMessage(content="You currently have no pending approvals.")],
            "flow_steps": steps,
            "token_usage_log": token_log[-30:],
            "last_intent": "direct_response",
        }
    return None


def handle_duplicate_email_confirmation(
    *,
    is_post_tool_return: bool,
    latest_text: str,
    last_ai_text: str,
    has_pending_email: bool,
    emp_id: str | None,
    steps: list[dict[str, Any]],
    token_log: list[dict[str, Any]],
) -> dict[str, Any] | None:
    """Guards against a duplicate bare 'yes' immediately after an email was already sent."""
    if is_post_tool_return or latest_text.strip().lower() not in {"yes", "y", "confirm", "send"}:
        return None

    if not has_pending_email and (
        "status: email sent" in last_ai_text or "email sent to" in last_ai_text
    ):
        steps = _append_step(
            steps,
            "Duplicate Confirmation Guard",
            "Ignored duplicate confirmation after email was already sent",
            emp_id,
        )
        return {
            "messages": [
                AIMessage(
                    content=(
                        "Your previous email has already been sent, so I didn't send a duplicate. "
                        "Let me know if you'd like to compose a new email or help with anything else."
                    )
                )
            ],
            "pending_email": None,
            "flow_steps": steps,
            "token_usage_log": token_log[-30:],
            "last_intent": "direct_response",
        }
    return None


def handle_email_cancellation(
    *,
    is_post_tool_return: bool,
    latest_text: str,
    last_ai_text: str,
    has_pending_email: bool,
    is_email_flow_active: bool,
    emp_id: str | None,
    steps: list[dict[str, Any]],
    token_log: list[dict[str, Any]],
) -> dict[str, Any] | None:
    """Deterministic cancellation guard when user replies NO / cancel to an email prompt."""
    if is_post_tool_return or latest_text.strip().lower() not in {
        "no",
        "n",
        "nope",
        "cancel",
        "dont send",
        "don't send",
        "stop",
        "abort",
    }:
        return None

    email_prompt_active = has_pending_email or is_email_flow_active or any(
        cue in last_ai_text
        for cue in (
            "yes / no",
            "yes or no",
            "resend the email",
            "send this email",
            "confirm with yes",
        )
    )
    if email_prompt_active:
        steps = _append_step(
            steps,
            "Email Cancellation Guard",
            "Cleared pending email after user declined confirmation",
            emp_id,
        )
        return {
            "messages": [
                AIMessage(
                    content="Okay, I've cancelled the email and won't send it. Let me know if you need anything else!"
                )
            ],
            "pending_email": None,
            "pending_escalation": None,
            "flow_steps": steps,
            "token_usage_log": token_log[-30:],
            "last_intent": "direct_response",
        }
    return None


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


def apply_tool_guardrails(
    *,
    ai_resp: AIMessage,
    emp_id: str | None,
    emp_profile: dict[str, Any] | None,
    steps: list[dict[str, Any]],
) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
    """Enforces RBAC, deduplicates lifecycle tool calls, injects audit IDs, and blocks employee_id spoofing."""
    if not getattr(ai_resp, "tool_calls", None):
        return None, steps

    role_title = str((emp_profile or {}).get("role_title") or "")
    is_hr = str((emp_profile or {}).get("department") or "").strip().upper() == "HR"
    is_admin = bool((emp_profile or {}).get("is_admin"))
    is_manager = is_admin or any(
        k in role_title.lower() for k in ("manager", "lead", "head", "director", "ceo", "vp", "chief")
    )
    names = {tc.get("name") for tc in ai_resp.tool_calls}

    if "trigger_lifecycle_workflow" in names and "create_ticket" in names:
        ai_resp.tool_calls = [
            tc for tc in ai_resp.tool_calls if tc.get("name") != "create_ticket"
        ]
        steps = _append_step(
            steps,
            "Lifecycle Guard",
            "Dropped redundant create_ticket alongside trigger_lifecycle_workflow",
            emp_id,
        )

    if "trigger_lifecycle_workflow" in names:
        if not (is_hr or is_admin):
            steps = _append_step(
                steps,
                "RBAC Guard",
                f"Blocked trigger_lifecycle_workflow for non-HR user {emp_id}",
                emp_id,
            )
            return (
                {
                    "messages": [
                        AIMessage(
                            content=(
                                "Access denied: Only **HR** team members or **Admins** can initiate "
                                "onboarding or offboarding workflows. No tickets or emails were created."
                            )
                        )
                    ],
                    "flow_steps": steps,
                    "last_intent": "rbac_denied",
                },
                steps,
            )
        for tc in ai_resp.tool_calls:
            if tc.get("name") == "trigger_lifecycle_workflow" and isinstance(tc.get("args"), dict):
                tc["args"]["triggered_by"] = emp_id or "CHAT_AGENT"

    if "decide_approval" in names:
        if not is_manager:
            steps = _append_step(
                steps,
                "RBAC Guard",
                f"Blocked decide_approval for non-manager user {emp_id}",
                emp_id,
            )
            return (
                {
                    "messages": [
                        AIMessage(
                            content=(
                                "Access denied: Only **Managers** (IT/HR) or **Admins** can approve "
                                "or reject approval requests."
                            )
                        )
                    ],
                    "flow_steps": steps,
                    "last_intent": "rbac_denied",
                },
                steps,
            )
        for tc in ai_resp.tool_calls:
            if tc.get("name") == "decide_approval" and isinstance(tc.get("args"), dict):
                tc["args"]["approver_id"] = emp_id

    # Anti-spoofing & single-day end_date normalization for self-service leave requests
    for tc in ai_resp.tool_calls:
        if tc.get("name") in {
            "submit_leave_request",
            "submit_expense_request",
            "request_hr_letter",
            "check_leave_balance",
        } and isinstance(tc.get("args"), dict):
            tc["args"]["employee_id"] = emp_id
            if tc.get("name") == "submit_leave_request":
                start_val = tc["args"].get("start_date")
                if start_val and not tc["args"].get("end_date"):
                    tc["args"]["end_date"] = start_val

    return None, steps


def handle_lifecycle_rbac_precheck(
    *,
    is_post_tool_return: bool,
    route_intent: str | None,
    latest_text: str,
    emp_id: str | None,
    emp_profile: dict[str, Any] | None,
    steps: list[dict[str, Any]],
) -> dict[str, Any] | None:
    """Blocks non-HR/non-Admin onboarding/offboarding requests before calling the LLM."""
    if is_post_tool_return:
        return None

    low = (latest_text or "").lower()
    is_lifecycle = route_intent == "lifecycle_action" or any(
        kw in low
        for kw in (
            "onboard",
            "on-board",
            "onboarding",
            "on-boarding",
            "offboard",
            "off-board",
            "offboarding",
            "off-boarding",
        )
    )
    if not is_lifecycle:
        return None

    is_hr = str((emp_profile or {}).get("department") or "").strip().upper() == "HR"
    is_admin = bool((emp_profile or {}).get("is_admin"))
    if is_hr or is_admin:
        return None

    steps = _append_step(
        steps,
        "RBAC Guard",
        f"Blocked lifecycle request before LLM for non-HR user {emp_id}",
        emp_id,
    )
    return {
        "messages": [
            AIMessage(
                content=(
                    "Access denied: Only **HR** team members or **Admins** can initiate "
                    "onboarding or offboarding workflows. No tickets or emails were created."
                )
            )
        ],
        "flow_steps": steps,
        "last_intent": "rbac_denied",
    }


def is_reply_to_assistant_question(last_ai_text: str, latest_text: str) -> bool:
    """Returns True when the assistant just asked for missing details and the user is answering it.

    Yields to explicit new top-level commands so a user can pivot out of an open question.
    """
    ai_low = (last_ai_text or "").strip().lower()
    user_clean = (latest_text or "").strip()
    if not ai_low or not user_clean:
        return False

    asked_for_input = ai_low.endswith("?") or any(
        cue in ai_low
        for cue in (
            "please provide",
            "could you provide",
            "please share",
            "could you share",
            "please specify",
            "which date",
            "what date",
            "effective date",
            "start date",
            "end date",
            "last working day",
            "yyyy-mm-dd",
        )
    )
    if not asked_for_input:
        return False

    is_explicit_pivot = (
        _is_assigned_tickets_request(user_clean)
        or _is_completion_request(user_clean)
        or _is_employee_details_request(user_clean)
        or _is_pure_policy_query(user_clean)
    )
    return not is_explicit_pivot