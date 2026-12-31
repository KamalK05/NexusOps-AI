"""LangGraph node implementations: thin orchestrator delegating deterministic flows to src.agents.flows."""

import json
import time
from typing import Any

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.runnables import RunnableConfig

from src.agents.flows.guards import (
    clear_stale_pending_states,
    detect_email_flow_active,
    handle_mail_disabled_gate,
)
from src.agents.flows.kb_search import handle_kb_search
from src.agents.flows.ticket_completion import handle_completion_flow
from src.agents.flows.ticket_creation import (
    handle_direct_ticket_request,
    handle_pending_escalation,
)
from src.agents.flows.ticket_lookup import handle_assigned_lookup, handle_employee_lookup
from src.agents.helpers import (
    _append_step,
    _extract_employee_id,
    _extract_ticket_id,
    _select_model_window,
)
from src.agents.intent_router import classify_intent
from src.agents.prompts import SYSTEM_PROMPT
from src.config.config import settings
from src.database.db import get_employee, lookup_tickets
from src.logging.logger import get_logger
from src.model.llm_factory import get_resilient_llm
from src.model.state import AssistantState
from src.security.pii_guard import pii_redactor
from src.tools import TOOLS

logger = get_logger("it_ops.graph", settings.log_dir, settings.log_level)

INTENT_TOOL_MAP: dict[str, set[str]] = {
    "approval_action": {"list_approvals", "decide_approval"},
    "self_service": {
        "submit_leave_request",
        "submit_expense_request",
        "request_hr_letter",
        "check_leave_balance",
    },
    "lifecycle_action": {"trigger_lifecycle_workflow"},
    "email_send": {"send_employee_email"},
}


def _select_tools_for_intent(intent: str | None) -> list[Any]:
    if not intent:
        return TOOLS
    allowed = INTENT_TOOL_MAP.get(intent)
    if not allowed:
        return TOOLS
    filtered = [t for t in TOOLS if getattr(t, "name", "") in allowed]
    return filtered or TOOLS


def context_and_intent_node(state: AssistantState, config: RunnableConfig) -> dict[str, Any]:
    """Loads the authenticated employee profile from SQLite without allowing chat text to overwrite it."""
    thread_id = config.get("configurable", {}).get("thread_id", "unknown")
    employee_id = state.get("employee_id")
    employee_profile = state.get("employee_profile")

    latest_text = ""
    for msg in reversed(state.get("messages", [])):
        if getattr(msg, "type", None) == "human" and isinstance(msg.content, str):
            latest_text = msg.content
            break

    if employee_id and (
        not employee_profile
        or str(employee_profile.get("employee_id") or "").upper() != str(employee_id).upper()
    ):
        employee_profile = get_employee(employee_id)

    logger.info(
        "Context and intent prepared",
        extra={"employee_id": employee_id, "thread_id": thread_id, "node": "context_and_intent"},
    )
    steps = _append_step(
        state.get("flow_steps", []),
        "Context & Intent",
        f"Authenticated session for {employee_id or 'unidentified employee'}",
        employee_id,
    )
    return {
        "employee_id": employee_id,
        "employee_profile": employee_profile,
        "flow_steps": steps,
        "error_message": None,
        "_latest_human_text": latest_text,
    }


def agent_decision_node(state: AssistantState, config: RunnableConfig) -> dict[str, Any]:
    thread_id = config.get("configurable", {}).get("thread_id", "unknown")
    latest_text = state.get("_latest_human_text") or ""
    for msg in reversed(state.get("messages", [])):
        if getattr(msg, "type", None) == "human" and isinstance(msg.content, str):
            latest_text = msg.content
            break

    emp_id = state.get("employee_id")
    emp_profile = state.get("employee_profile")
    steps = list(state.get("flow_steps", []))
    token_log = list(state.get("token_usage_log", []))
    tool_events = list(state.get("tool_events", []))
    all_messages = list(state.get("messages", []))

    is_post_tool_return = bool(all_messages) and isinstance(all_messages[-1], ToolMessage)
    is_bare_emp_id = bool(_extract_employee_id(latest_text)) and len(latest_text.strip()) <= 12
    is_email_flow_active = detect_email_flow_active(state, all_messages, latest_text)

    # Fast-path deterministic summary for read-only list_approvals tool return
    if is_post_tool_return and getattr(all_messages[-1], "name", None) == "list_approvals":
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

    pending_esc, pending_comp, pending_lookup = clear_stale_pending_states(
        latest_text,
        is_post_tool_return,
        is_email_flow_active,
        is_bare_emp_id,
        dict(state.get("pending_escalation") or {}),
        dict(state.get("pending_completion") or {}),
        dict(state.get("pending_assigned_lookup") or {}),
    )

    # Guard against a duplicate bare "yes" immediately after an email was already sent
    if not is_post_tool_return and latest_text.strip().lower() in {"yes", "y", "confirm", "send"}:
        last_ai_text = next(
            (
                str(m.content).lower()
                for m in reversed(all_messages[:-1])
                if getattr(m, "type", None) == "ai" and m.content
            ),
            "",
        )
        if not state.get("pending_email") and (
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

    # Deterministic cancellation guard when user replies NO / cancel to an email prompt
    if not is_post_tool_return and latest_text.strip().lower() in {
        "no",
        "n",
        "nope",
        "cancel",
        "dont send",
        "don't send",
        "stop",
        "abort",
    }:
        last_ai_text = next(
            (
                str(m.content).lower()
                for m in reversed(all_messages[:-1])
                if getattr(m, "type", None) == "ai" and m.content
            ),
            "",
        )
        email_prompt_active = bool(state.get("pending_email")) or is_email_flow_active or any(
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

    _last_ai = next(
        (
            str(m.content).lower()
            for m in reversed(all_messages[:-1])
            if getattr(m, "type", None) == "ai" and m.content
        ),
        "",
    )

    # Structured Pydantic intent classification (skipped on post-tool returns & active pending flows)
    route = None
    if not is_post_tool_return and not (pending_esc or pending_comp or pending_lookup or is_email_flow_active):
        route = classify_intent(latest_text, last_ai_text=_last_ai, config=config)
        if route is not None:
            steps = _append_step(
                steps,
                "Intent Router",
                f"{route.intent} (confidence={route.confidence:.2f})",
                emp_id,
            )

    allow_kb_search = route is None or route.intent in {"policy_lookup", "incident_report"}
    if route is not None and route.intent in {
        "self_service",
        "approval_action",
        "lifecycle_action",
        "email_send",
    }:
        allow_kb_search = False

    for result in (
        handle_mail_disabled_gate(
            is_post_tool_return=is_post_tool_return,
            is_email_flow_active=is_email_flow_active,
            latest_text=latest_text,
            emp_id=emp_id,
            steps=steps,
            token_log=token_log,
        ),
        handle_completion_flow(
            latest_text=latest_text,
            emp_id=emp_id,
            pending_comp=pending_comp,
            is_post_tool_return=is_post_tool_return,
            steps=steps,
            tool_events=tool_events,
            token_log=token_log,
        ),
        handle_assigned_lookup(
            latest_text=latest_text,
            emp_id=emp_id,
            pending_lookup=pending_lookup,
            is_post_tool_return=is_post_tool_return,
            steps=steps,
            tool_events=tool_events,
            token_log=token_log,
        ),
        handle_pending_escalation(
            latest_text=latest_text,
            emp_id=emp_id,
            pending_esc=pending_esc,
            steps=steps,
            tool_events=tool_events,
            token_log=token_log,
        ),
        handle_employee_lookup(
            latest_text=latest_text,
            emp_id=emp_id,
            is_post_tool_return=is_post_tool_return,
            is_email_flow_active=is_email_flow_active,
            steps=steps,
            tool_events=tool_events,
        ),
        handle_direct_ticket_request(
            state=state,
            all_messages=all_messages,
            latest_text=latest_text,
            emp_id=emp_id,
            is_post_tool_return=is_post_tool_return,
            is_email_flow_active=is_email_flow_active,
            is_bare_emp_id=is_bare_emp_id,
            steps=steps,
            tool_events=tool_events,
            token_log=token_log,
        ),
        None
        if not allow_kb_search
        else handle_kb_search(
            latest_text=latest_text,
            emp_id=emp_id,
            thread_id=thread_id,
            is_post_tool_return=is_post_tool_return,
            is_email_flow_active=is_email_flow_active,
            logger=logger,
            steps=steps,
            tool_events=tool_events,
            token_log=token_log,
            route_intent=route.intent if route is not None else None,
        ),
    ):
        if result is not None:
            return result

    mentioned_tid = _extract_ticket_id(latest_text)
    grounded_ticket_ctx = ""
    if mentioned_tid:
        tk_matches = lookup_tickets(ticket_id=mentioned_tid)
        if tk_matches:
            grounded_ticket_ctx = (
                "[Authoritative Ticket Record from SQLite — Do NOT guess or alter assignee/owner IDs]\n"
                + json.dumps(tk_matches[0], default=str)
            )

    settings.validate_runtime()
    t0 = time.perf_counter()
    updated_summary, new_sum_count, window_msgs, sum_token_entry = _select_model_window(
        messages=all_messages,
        existing_summary=state.get("conversation_summary"),
        summarized_count=int(state.get("summarized_message_count") or 0),
        config=config,
    )

    session_info = f"[Session State] Authenticated employee_id: {emp_id or 'None'}"
    if emp_profile:
        session_info += (
            f" | Name: {emp_profile.get('full_name') or 'Unknown'}"
            f" | Email: {emp_profile.get('email') or 'Unknown'}"
        )

    leave_rule = (
        "[Leave Rule] For single-day leave requests (e.g., 'on YYYY-MM-DD'), "
        "set end_date equal to start_date and submit directly without asking for an end date "
        "or adding email signature notes."
    )

    active_tools = _select_tools_for_intent(route.intent if route is not None else None)
    llm = get_resilient_llm(temperature=0.1).bind_tools(active_tools)
    msgs_with_ctx: list[Any] = [
        SystemMessage(content=SYSTEM_PROMPT),
        SystemMessage(content=session_info),
        SystemMessage(content=leave_rule),
    ]
    if grounded_ticket_ctx:
        msgs_with_ctx.append(SystemMessage(content=grounded_ticket_ctx))
    if updated_summary:
        msgs_with_ctx.append(SystemMessage(content=f"[Earlier Summary]\n{updated_summary}"))
    msgs_with_ctx.extend(window_msgs)

    combined_mapping: dict[str, str] = {}
    scrubbed_msgs: list[Any] = []
    for m in msgs_with_ctx:
        if isinstance(m, HumanMessage) and isinstance(m.content, str):
            r = pii_redactor.redact(m.content)
            combined_mapping.update(r.mapping)
            scrubbed_msgs.append(HumanMessage(content=r.redacted_text))
        else:
            scrubbed_msgs.append(m)

    try:
        ai_resp: AIMessage = llm.invoke(scrubbed_msgs, config=config)
    except Exception as exc:
        logger.error(
            "Agent LLM invocation failed",
            extra={"employee_id": emp_id, "thread_id": thread_id, "error": str(exc)},
            exc_info=True,
        )
        fallback_msg = AIMessage(
            content=(
                "I hit a temporary error while finishing your request, so no action was lost. "
                "Please retry in a moment."
            )
        )
        return {
            "messages": [fallback_msg],
            "flow_steps": steps,
            "error_message": str(exc),
            "last_intent": "error_fallback",
        }

    # Deterministic guardrails: enforce RBAC, prevent double tool calls, and block ID spoofing
    role_title = str((emp_profile or {}).get("role_title") or "")
    is_hr = str((emp_profile or {}).get("department") or "").strip().upper() == "HR"
    is_admin = bool((emp_profile or {}).get("is_admin"))
    is_manager = is_admin or any(
        k in role_title.lower() for k in ("manager", "lead", "head", "director", "ceo", "vp", "chief")
    )

    if getattr(ai_resp, "tool_calls", None):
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

        if "trigger_lifecycle_workflow" in names and not (is_hr or is_admin):
            steps = _append_step(
                steps,
                "RBAC Guard",
                f"Blocked trigger_lifecycle_workflow for non-HR user {emp_id}",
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

        if "decide_approval" in names:
            if not is_manager:
                steps = _append_step(
                    steps,
                    "RBAC Guard",
                    f"Blocked decide_approval for non-manager user {emp_id}",
                    emp_id,
                )
                return {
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
                }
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

    if isinstance(ai_resp.content, str) and combined_mapping:
        ai_resp.content = pii_redactor.restore(ai_resp.content, combined_mapping)

    latency_ms = round((time.perf_counter() - t0) * 1000, 2)
    usage = getattr(ai_resp, "usage_metadata", None) or {}
    resp_meta = getattr(ai_resp, "response_metadata", None) or {}
    legacy_usage = resp_meta.get("token_usage") or resp_meta.get("usage") or {}
    p_tok = int(usage.get("input_tokens") or legacy_usage.get("prompt_tokens") or legacy_usage.get("input_tokens") or 0)
    c_tok = int(usage.get("output_tokens") or legacy_usage.get("completion_tokens") or legacy_usage.get("output_tokens") or 0)
    t_tok = int(usage.get("total_tokens") or legacy_usage.get("total_tokens") or (p_tok + c_tok))

    if sum_token_entry:
        token_log.append(sum_token_entry)
    token_log.append({
        "node": "agent_decision",
        "model": settings.openai_model,
        "prompt_tokens": p_tok,
        "completion_tokens": c_tok,
        "total_tokens": t_tok,
        "latency_ms": latency_ms,
    })

    logger.info(
        "Agent LLM step completed",
        extra={
            "employee_id": emp_id,
            "thread_id": thread_id,
            "node": "agent_decision",
            "model": settings.openai_model,
            "prompt_tokens": p_tok,
            "completion_tokens": c_tok,
            "total_tokens": t_tok,
            "latency_ms": latency_ms,
        },
    )

    return {
        "messages": [ai_resp],
        "conversation_summary": updated_summary,
        "summarized_message_count": new_sum_count,
        "token_usage_log": token_log[-30:],
        "flow_steps": steps,
        "last_intent": "tool_call" if getattr(ai_resp, "tool_calls", None) else "direct_response",
    }


def record_tool_events_node(state: AssistantState, config: RunnableConfig) -> dict[str, Any]:
    thread_id = config.get("configurable", {}).get("thread_id", "unknown")
    events = list(state.get("tool_events", []))
    seen_ids = {ev.get("tool_call_id") for ev in events if ev.get("tool_call_id")}
    steps = list(state.get("flow_steps", []))
    emp_id = state.get("employee_id")
    last_created = state.get("last_created_ticket")
    pending_email = state.get("pending_email")

    for msg in reversed(state.get("messages", [])):
        if getattr(msg, "type", None) == "human":
            break
        if isinstance(msg, ToolMessage) and msg.tool_call_id not in seen_ids:
            try:
                parsed = json.loads(msg.content) if isinstance(msg.content, str) else {}
            except json.JSONDecodeError:
                parsed = {"raw": msg.content}
            if isinstance(parsed, dict) and parsed.get("created") and parsed.get("ticket"):
                last_created = parsed["ticket"]
            if msg.name == "send_employee_email" and isinstance(parsed, dict) and parsed.get("sent") is True:
                pending_email = None
            events.append({"tool_name": msg.name, "tool_call_id": msg.tool_call_id, "payload": parsed})
            seen_ids.add(msg.tool_call_id)
            steps = _append_step(steps, msg.name or "tool", f"Executed {msg.name}", emp_id)
            logger.info(
                "Recorded tool output",
                extra={"employee_id": emp_id, "thread_id": thread_id, "node": "record_tool_events", "tool": msg.name},
            )

    return {
        "tool_events": events[-25:],
        "flow_steps": steps,
        "last_created_ticket": last_created,
        "pending_email": pending_email,
    }