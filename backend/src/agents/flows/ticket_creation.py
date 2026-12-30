"""FLOW B (guided escalation) and direct ticket creation with KB-first check."""

import json
import time
from typing import Any

from langchain_core.messages import AIMessage

from src.agents.helpers import (
    _append_step,
    _build_jira_description,
    _estimate_tokens,
    _extract_ticket_id,
    _filter_relevant_kb_articles,
    _format_kb_response,
    _is_assigned_tickets_request,
    _is_completion_request,
    _is_informational_query,
    _parse_yes_no,
)
from src.config.config import settings
from src.knowledge.kb_ingestion import hybrid_kb_search
from src.tools import (
    _TICKET_VERB_RE,
    create_ticket_tool,
    has_concrete_symptom_signal,
    infer_priority_from_keywords,
    infer_support_team,
    is_vague_ticket_request,
    polish_issue_summary,
    synthesize_ticket_fields,
)


def check_kb_before_ticket(
    issue_text: str,
    latest_text: str,
    active_emp: str | None,
    steps: list[dict[str, Any]],
    tool_events: list[dict[str, Any]],
    token_log: list[dict[str, Any]],
) -> dict[str, Any] | None:
    """Runs hybrid KB search before ticket creation; returns a YES/NO prompt only if relevant guides exist."""
    t_kb = time.perf_counter()
    raw_articles = hybrid_kb_search(query=issue_text, top_k=3)
    articles = _filter_relevant_kb_articles(
        query=issue_text,
        articles=raw_articles,
        min_hybrid_score=0.55,
    )
    kb_latency_ms = round((time.perf_counter() - t_kb) * 1000, 2)
    if not articles:
        return None

    tool_events.append({
        "tool_name": "knowledge_search",
        "tool_call_id": f"kb-{int(time.time() * 1000)}",
        "payload": {
            "found": True,
            "retrieval_mode": "hybrid_cosine_bm25",
            "raw_count": len(raw_articles),
            "filtered_count": len(articles),
            "articles": articles,
        },
    })
    steps = _append_step(
        steps,
        "knowledge_search",
        f"Retrieved {len(articles)} relevant local KB guides (from {len(raw_articles)} candidates) before ticket creation",
        active_emp,
    )
    response_text = _format_kb_response(articles, offer_ticket=True)
    new_esc = {
        "stage": "awaiting_yes_no",
        "initial_query": issue_text,
        "employee_id": active_emp,
        "kb_checked": True,
    }
    token_log.append({
        "node": "deterministic_workflow",
        "model": settings.openai_model,
        "prompt_tokens": _estimate_tokens(latest_text),
        "completion_tokens": _estimate_tokens(response_text),
        "total_tokens": _estimate_tokens(latest_text) + _estimate_tokens(response_text),
        "latency_ms": kb_latency_ms,
    })
    return {
        "messages": [AIMessage(content=response_text)],
        "pending_escalation": new_esc,
        "tool_events": tool_events[-25:],
        "token_usage_log": token_log[-30:],
        "flow_steps": steps,
        "last_intent": "troubleshooting_yes_no_prompt",
    }


def _create_ticket_and_format(
    *,
    issue_text: str,
    combined_context: str,
    latest_text: str,
    active_emp: str | None,
    tool_call_prefix: str,
    step_label: str,
    steps: list[dict[str, Any]],
    tool_events: list[dict[str, Any]],
    token_log: list[dict[str, Any]],
    include_token_log: bool = True,
) -> dict[str, Any]:
    decided_team = infer_support_team(combined_context)
    decided_priority = infer_priority_from_keywords(combined_context)
    clean_subject, clean_desc = synthesize_ticket_fields(issue_text, decided_team, decided_priority)
    category_name = (
        "VPN & Network"
        if "vpn" in combined_context.lower()
        else ("Leave & Attendance" if decided_team == "HR" else "General Support")
    )
    structured_desc = _build_jira_description(
        employee_id=active_emp,
        support_team=decided_team,
        priority=decided_priority,
        issue_details=clean_desc,
        category=category_name,
    )

    raw_res = create_ticket_tool.invoke({
        "employee_id": active_emp,
        "support_team": decided_team,
        "category": category_name,
        "priority": decided_priority,
        "subject": clean_subject,
        "description": structured_desc,
    })
    parsed = json.loads(raw_res)
    tool_events.append({
        "tool_name": "create_ticket",
        "tool_call_id": f"{tool_call_prefix}-{int(time.time() * 1000)}",
        "payload": parsed,
    })
    steps = _append_step(
        steps,
        "create_ticket",
        f"{step_label} {decided_team} ticket (Priority: {decided_priority})",
        active_emp,
    )

    if parsed.get("created"):
        tk = parsed["ticket"]
        display_desc = tk.get("description") or structured_desc
        msg = (
            f"I've triaged and created your **{decided_team}** support ticket:\n"
            f"- **Ticket ID:** **`{tk['ticket_id']}`**\n"
            f"- **Subject:** {tk.get('subject') or clean_subject}\n"
            f"- **Department & Priority:** `{decided_team}` (`{'CORPIT-*' if decided_team == 'IT' else 'CORPHR-*'}`) • `{decided_priority}`\n"
            f"- **Employee ID:** `{active_emp}`\n"
            f"- **Description:** {display_desc}\n"
            f"- **Ticket Link:** [{tk['ticket_id']}]({tk['jira_url']})"
        )
        out: dict[str, Any] = {
            "messages": [AIMessage(content=msg)],
            "pending_escalation": None,
            "last_created_ticket": tk,
            "tool_events": tool_events[-25:],
            "flow_steps": steps,
            "last_intent": "ticket_auto_created",
        }
        if include_token_log:
            token_log.append({
                "node": "deterministic_workflow",
                "model": settings.openai_model,
                "prompt_tokens": _estimate_tokens(latest_text),
                "completion_tokens": _estimate_tokens(msg),
                "total_tokens": _estimate_tokens(latest_text) + _estimate_tokens(msg),
                "latency_ms": 0.0,
            })
            out["token_usage_log"] = token_log[-30:]
        return out

    err_txt = parsed.get("message") or parsed.get("error") or "Could not create ticket."
    out = {
        "messages": [AIMessage(content=err_txt)],
        "pending_escalation": None,
        "tool_events": tool_events[-25:],
        "flow_steps": steps,
        "last_intent": "ticket_creation_failed",
    }
    if include_token_log:
        token_log.append({
            "node": "deterministic_workflow",
            "model": settings.openai_model,
            "prompt_tokens": _estimate_tokens(latest_text),
            "completion_tokens": _estimate_tokens(err_txt),
            "total_tokens": _estimate_tokens(latest_text) + _estimate_tokens(err_txt),
            "latency_ms": 0.0,
        })
        out["token_usage_log"] = token_log[-30:]
    return out


def handle_pending_escalation(
    *,
    latest_text: str,
    emp_id: str | None,
    pending_esc: dict[str, Any],
    steps: list[dict[str, Any]],
    tool_events: list[dict[str, Any]],
    token_log: list[dict[str, Any]],
) -> dict[str, Any] | None:
    if not pending_esc:
        return None

    stage = pending_esc.get("stage")
    if stage == "awaiting_yes_no":
        yn = _parse_yes_no(latest_text)
        if yn is False:
            steps = _append_step(steps, "Troubleshooting Resolved", "User indicated issue does not need ticket", emp_id)
            resolved_msg = "Glad to hear it! Let me know if anything else comes up."
            token_log.append({
                "node": "deterministic_workflow",
                "model": settings.openai_model,
                "prompt_tokens": _estimate_tokens(latest_text),
                "completion_tokens": _estimate_tokens(resolved_msg),
                "total_tokens": _estimate_tokens(latest_text) + _estimate_tokens(resolved_msg),
                "latency_ms": 0.0,
            })
            return {
                "messages": [AIMessage(content=resolved_msg)],
                "pending_escalation": None,
                "token_usage_log": token_log[-30:],
                "flow_steps": steps,
                "last_intent": "escalation_declined",
            }
        if yn is True:
            initial_issue = (pending_esc.get("initial_query") or "").strip()
            has_usable_issue = (
                len(initial_issue) >= 6
                and _parse_yes_no(initial_issue) is None
                and not is_vague_ticket_request(initial_issue)
                and not _is_informational_query(initial_issue)
                and has_concrete_symptom_signal(initial_issue)
            )
            pending_esc["employee_id"] = emp_id
            pending_esc["stage"] = "awaiting_description"
            pending_esc["kb_checked"] = True
            if has_usable_issue:
                latest_text = initial_issue
                stage = "awaiting_description"
            else:
                steps = _append_step(steps, "Requesting Description", f"Using authenticated Employee ID {emp_id}", emp_id)
                prompt_msg = "Please share a **brief description** of what you're experiencing so I can route and log the ticket automatically."
                token_log.append({
                    "node": "deterministic_workflow",
                    "model": settings.openai_model,
                    "prompt_tokens": _estimate_tokens(latest_text),
                    "completion_tokens": _estimate_tokens(prompt_msg),
                    "total_tokens": _estimate_tokens(latest_text) + _estimate_tokens(prompt_msg),
                    "latency_ms": 0.0,
                })
                return {
                    "messages": [AIMessage(content=prompt_msg)],
                    "pending_escalation": pending_esc,
                    "token_usage_log": token_log[-30:],
                    "flow_steps": steps,
                    "last_intent": "escalation_need_description",
                }
        else:
            prompt_msg = "If the issue still persists and needs further troubleshooting or a ticket, please reply **YES** or **NO**."
            token_log.append({
                "node": "deterministic_workflow",
                "model": settings.openai_model,
                "prompt_tokens": _estimate_tokens(latest_text),
                "completion_tokens": _estimate_tokens(prompt_msg),
                "total_tokens": _estimate_tokens(latest_text) + _estimate_tokens(prompt_msg),
                "latency_ms": 0.0,
            })
            return {
                "messages": [AIMessage(content=prompt_msg)],
                "pending_escalation": pending_esc,
                "token_usage_log": token_log[-30:],
                "flow_steps": steps,
                "last_intent": "escalation_awaiting_yes_no",
            }

    if stage == "awaiting_description":
        active_emp = emp_id or pending_esc.get("employee_id")
        init_q = (pending_esc.get("initial_query") or "").strip()
        issue_text = latest_text.strip()
        if (
            _parse_yes_no(issue_text) is not None
            or is_vague_ticket_request(issue_text)
            or _is_informational_query(issue_text)
            or not has_concrete_symptom_signal(issue_text)
        ):
            if (
                len(init_q) >= 6
                and _parse_yes_no(init_q) is None
                and not is_vague_ticket_request(init_q)
                and not _is_informational_query(init_q)
                and has_concrete_symptom_signal(init_q)
            ):
                issue_text = init_q
            else:
                prompt_msg = (
                    "Could you share a few concrete details about the issue "
                    "(for example, what is not working, any error message, or the affected device/application) "
                    "so I can log a clear ticket?"
                )
                token_log.append({
                    "node": "deterministic_workflow",
                    "model": settings.openai_model,
                    "prompt_tokens": _estimate_tokens(latest_text),
                    "completion_tokens": _estimate_tokens(prompt_msg),
                    "total_tokens": _estimate_tokens(latest_text) + _estimate_tokens(prompt_msg),
                    "latency_ms": 0.0,
                })
                return {
                    "messages": [AIMessage(content=prompt_msg)],
                    "pending_escalation": pending_esc,
                    "token_usage_log": token_log[-30:],
                    "flow_steps": steps,
                    "last_intent": "escalation_need_description",
                }

        if not pending_esc.get("kb_checked"):
            kb_resp = check_kb_before_ticket(
                issue_text=issue_text,
                latest_text=latest_text,
                active_emp=active_emp,
                steps=steps,
                tool_events=tool_events,
                token_log=token_log,
            )
            if kb_resp is not None:
                return kb_resp

        combined_context = issue_text if init_q.lower() == issue_text.lower() else f"{init_q} {issue_text}".strip()
        return _create_ticket_and_format(
            issue_text=issue_text,
            combined_context=combined_context,
            latest_text=latest_text,
            active_emp=active_emp,
            tool_call_prefix="auto-tk",
            step_label="Auto-created",
            steps=steps,
            tool_events=tool_events,
            token_log=token_log,
            include_token_log=True,
        )

    return None


def handle_direct_ticket_request(
    *,
    state: dict[str, Any],
    all_messages: list[Any],
    latest_text: str,
    emp_id: str | None,
    is_post_tool_return: bool,
    is_email_flow_active: bool,
    is_bare_emp_id: bool,
    steps: list[dict[str, Any]],
    tool_events: list[dict[str, Any]],
    token_log: list[dict[str, Any]],
) -> dict[str, Any] | None:
    if (
        is_post_tool_return
        or is_email_flow_active
        or is_bare_emp_id
        or not (is_vague_ticket_request(latest_text) or (_TICKET_VERB_RE.search(latest_text) and not _is_informational_query(latest_text)))
        or _extract_ticket_id(latest_text)
        or _is_completion_request(latest_text)
        or _is_assigned_tickets_request(latest_text)
    ):
        return None

    effective_issue_text = latest_text
    has_concrete_details = not is_vague_ticket_request(latest_text) and has_concrete_symptom_signal(latest_text)

    # Only reuse a previous human message when continuing an active incident prompt,
    # NEVER after a pure policy lookup (e.g., "VPN policy" -> "Help to create a ticket.").
    if (
        not has_concrete_details
        and not state.get("last_created_ticket")
        and state.get("last_intent") == "troubleshooting_yes_no_prompt"
    ):
        for prev_msg in reversed(all_messages[:-1]):
            if getattr(prev_msg, "type", None) == "human" and isinstance(prev_msg.content, str):
                candidate = prev_msg.content.strip()
                if (
                    len(candidate) >= 6
                    and _parse_yes_no(candidate) is None
                    and not is_vague_ticket_request(candidate)
                    and not _is_informational_query(candidate)
                    and has_concrete_symptom_signal(candidate)
                ):
                    effective_issue_text = candidate
                    has_concrete_details = True
                    break

    topic_hint = polish_issue_summary(effective_issue_text) if has_concrete_details else ""
    hint_clause = f" regarding **{topic_hint}**" if topic_hint and len(topic_hint) >= 3 else ""
    explicit_ticket_verb = bool(_TICKET_VERB_RE.search(latest_text))

    if has_concrete_details:
        if not explicit_ticket_verb:
            kb_resp = check_kb_before_ticket(
                issue_text=effective_issue_text,
                latest_text=latest_text,
                active_emp=emp_id,
                steps=steps,
                tool_events=tool_events,
                token_log=token_log,
            )
            if kb_resp is not None:
                return kb_resp

        return _create_ticket_and_format(
            issue_text=effective_issue_text,
            combined_context=effective_issue_text,
            latest_text=latest_text,
            active_emp=emp_id,
            tool_call_prefix="direct-tk",
            step_label="Direct-created",
            steps=steps,
            tool_events=tool_events,
            token_log=token_log,
            include_token_log=False,
        )

    new_esc = {
        "stage": "awaiting_description",
        "initial_query": latest_text,
        "employee_id": emp_id,
        "kb_checked": False,
    }
    reply_txt = (
        f"I'd be glad to create a support ticket for you. "
        f"Before I create it, could you share the specific details{hint_clause}—such as **what is failing**, "
        "**any error message**, and **your device/OS**—so the ticket has actionable context?"
    )
    steps = _append_step(steps, "Clarifying Ticket Details", "Requested concrete issue details", emp_id)
    return {
        "messages": [AIMessage(content=reply_txt)],
        "pending_escalation": new_esc,
        "flow_steps": steps,
        "last_intent": "escalation_need_description",
    }