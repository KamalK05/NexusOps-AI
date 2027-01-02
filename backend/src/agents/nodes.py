"""LangGraph node implementations: thin orchestrator delegating deterministic flows to src.agents.flows."""

import json
import time
from typing import Any

from langchain_core.messages import AIMessage, ToolMessage
from langchain_core.runnables import RunnableConfig

from src.agents.flows.guards import (
    apply_tool_guardrails,
    clear_stale_pending_states,
    detect_email_flow_active,
    handle_duplicate_email_confirmation,
    handle_email_cancellation,
    handle_empty_approvals_fast_path,
    handle_lifecycle_rbac_precheck,
    handle_mail_disabled_gate,
    is_reply_to_assistant_question,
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
    build_agent_messages,
    extract_token_usage,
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
    has_pending_email = bool(state.get("pending_email"))
    last_ai_text = next(
        (
            str(m.content).lower()
            for m in reversed(all_messages[:-1])
            if getattr(m, "type", None) == "ai" and m.content
        ),
        "",
    )

    # 1. Fast-path & email confirmation/cancellation guards
    early = handle_empty_approvals_fast_path(
        is_post_tool_return=is_post_tool_return,
        all_messages=all_messages,
        emp_id=emp_id,
        steps=steps,
        token_log=token_log,
    )
    if early is not None:
        return early

    pending_esc, pending_comp, pending_lookup = clear_stale_pending_states(
        latest_text,
        is_post_tool_return,
        is_email_flow_active,
        is_bare_emp_id,
        dict(state.get("pending_escalation") or {}),
        dict(state.get("pending_completion") or {}),
        dict(state.get("pending_assigned_lookup") or {}),
    )

    for guard_result in (
        handle_duplicate_email_confirmation(
            is_post_tool_return=is_post_tool_return,
            latest_text=latest_text,
            last_ai_text=last_ai_text,
            has_pending_email=has_pending_email,
            emp_id=emp_id,
            steps=steps,
            token_log=token_log,
        ),
        handle_email_cancellation(
            is_post_tool_return=is_post_tool_return,
            latest_text=latest_text,
            last_ai_text=last_ai_text,
            has_pending_email=has_pending_email,
            is_email_flow_active=is_email_flow_active,
            emp_id=emp_id,
            steps=steps,
            token_log=token_log,
        ),
    ):
        if guard_result is not None:
            return guard_result

    # 2. Conversational follow-up detection & intent classification
    is_followup_reply = (
        not is_post_tool_return
        and not (pending_esc or pending_comp or pending_lookup)
        and is_reply_to_assistant_question(last_ai_text, latest_text)
    )

    route = None
    if (
        not is_post_tool_return
        and not is_followup_reply
        and not (pending_esc or pending_comp or pending_lookup or is_email_flow_active)
    ):
        route = classify_intent(latest_text, last_ai_text=last_ai_text, config=config)
        if route is not None:
            steps = _append_step(
                steps,
                "Intent Router",
                f"{route.intent} (confidence={route.confidence:.2f})",
                emp_id,
            )

    allow_ticket_heuristic = not is_followup_reply and (
        route is None or route.intent == "incident_report"
    )
    allow_kb_search = not is_followup_reply and (
        route is None or route.intent in {"policy_lookup", "incident_report"}
    )

    # 3. Deterministic workflow & security handlers
    for result in (
        handle_lifecycle_rbac_precheck(
            is_post_tool_return=is_post_tool_return,
            route_intent=route.intent if route is not None else None,
            latest_text=latest_text,
            emp_id=emp_id,
            emp_profile=emp_profile,
            steps=steps,
        ),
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
        None
        if not allow_ticket_heuristic
        else handle_direct_ticket_request(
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

    # 4. Build context + PII-redacted prompt stack & invoke LLM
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

    scrubbed_msgs, combined_mapping = build_agent_messages(
        system_prompt=SYSTEM_PROMPT,
        emp_id=emp_id,
        emp_profile=emp_profile,
        grounded_ticket_ctx=grounded_ticket_ctx,
        updated_summary=updated_summary,
        window_msgs=window_msgs,
    )
    active_tools = (
        TOOLS
        if is_followup_reply
        else _select_tools_for_intent(route.intent if route is not None else None)
    )
    llm = get_resilient_llm(temperature=0.1).bind_tools(active_tools)

    try:
        ai_resp: AIMessage = llm.invoke(scrubbed_msgs, config=config)
    except Exception as exc:
        logger.error(
            "Agent LLM invocation failed",
            extra={"employee_id": emp_id, "thread_id": thread_id, "error": str(exc)},
            exc_info=True,
        )
        return {
            "messages": [
                AIMessage(
                    content=(
                        "I hit a temporary error while finishing your request, so no action was lost. "
                        "Please retry in a moment."
                    )
                )
            ],
            "flow_steps": steps,
            "error_message": str(exc),
            "last_intent": "error_fallback",
        }

    # 5. Deterministic RBAC / anti-spoofing / deduplication guardrails
    blocked_result, steps = apply_tool_guardrails(
        ai_resp=ai_resp,
        emp_id=emp_id,
        emp_profile=emp_profile,
        steps=steps,
    )
    if blocked_result is not None:
        return blocked_result

    if isinstance(ai_resp.content, str) and combined_mapping:
        ai_resp.content = pii_redactor.restore(ai_resp.content, combined_mapping)

    latency_ms = round((time.perf_counter() - t0) * 1000, 2)
    p_tok, c_tok, t_tok = extract_token_usage(ai_resp)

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