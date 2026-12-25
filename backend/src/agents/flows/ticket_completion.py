"""FLOW A: Verified ticket completion ('Done') workflow."""

import json
import time
from typing import Any

from langchain_core.messages import AIMessage

from src.agents.helpers import (
    _append_step,
    _estimate_tokens,
    _extract_ticket_id,
    _is_completion_request,
    _parse_yes_no,
)
from src.config.config import settings
from src.database.db import lookup_tickets
from src.tools import complete_ticket_tool


def _format_in_progress_tickets_for_user(emp_id: str) -> tuple[str, list[dict[str, Any]]]:
    """Finds unique 'In Progress' tickets created by or assigned to emp_id."""
    by_id: dict[str, dict[str, Any]] = {}
    for tk in lookup_tickets(employee_id=emp_id) or []:
        tid = str(tk.get("ticket_id") or "").strip().upper()
        if tid:
            by_id[tid] = tk
    for tk in lookup_tickets(assigned_to=emp_id) or []:
        tid = str(tk.get("ticket_id") or "").strip().upper()
        if tid:
            by_id[tid] = tk

    in_progress = [
        tk for tk in by_id.values()
        if str(tk.get("status") or "").strip().lower() == "in progress"
    ]
    if not in_progress:
        return (
            "I couldn't find any **`In Progress`** tickets associated with your account "
            f"(`{emp_id}`) to move to **Done**. Only tickets in **`In Progress`** status can be completed.\n\n"
            "If you have a specific Ticket ID in mind, please share it (e.g., `CORPIT-1001` or `CORPHR-1001`).",
            [],
        )

    lines = [
        "I found the following **`In Progress`** ticket(s) for you. Which one would you like to move to **Done**?\n"
    ]
    for tk in in_progress:
        lines.append(
            f"- **`{tk['ticket_id']}`** — {tk.get('subject', 'No subject')} "
            f"({tk.get('support_team', '?')} • {tk.get('priority', '?')})"
        )
    lines.append("\nReply with the **Ticket ID** (e.g., `" + in_progress[0]["ticket_id"] + "`).")
    return "\n".join(lines), in_progress


def verify_and_prompt_completion(
    tid: str,
    confirmed_emp: str,
    latest_text: str,
    steps: list[dict[str, Any]],
    token_log: list[dict[str, Any]],
) -> dict[str, Any]:
    """Validates ticket existence, ownership, and 'In Progress' status, then returns YES/NO confirmation."""
    matches = lookup_tickets(ticket_id=tid)
    if not matches:
        fail_msg = (
            f"I couldn't find ticket **`{tid}`** in our records. "
            "Please check the Ticket ID and let me know if you'd like to try again."
        )
        steps = _append_step(steps, "Completion Check", "Ticket ID not found", confirmed_emp)
        token_log.append({"node": "deterministic_workflow", "model": settings.openai_model, "prompt_tokens": _estimate_tokens(latest_text), "completion_tokens": _estimate_tokens(fail_msg), "total_tokens": _estimate_tokens(latest_text) + _estimate_tokens(fail_msg), "latency_ms": 0.0})
        return {
            "messages": [AIMessage(content=fail_msg)],
            "pending_completion": None,
            "token_usage_log": token_log[-30:],
            "flow_steps": steps,
            "last_intent": "completion_failed_not_found",
        }

    tk = matches[0]
    associated_ids = {
        str(tk.get("employee_id") or "").strip().upper(),
        str(tk.get("assigned_to") or "").strip().upper(),
    } - {""}
    if confirmed_emp.strip().upper() not in associated_ids:
        fail_msg = (
            f"Your Employee ID **`{confirmed_emp}`** is not associated with ticket **`{tk['ticket_id']}`**. "
            "Verification failed, so no changes were made to the ticket status."
        )
        steps = _append_step(steps, "Completion Check", "Employee ID mismatch; stopped", confirmed_emp)
        token_log.append({"node": "deterministic_workflow", "model": settings.openai_model, "prompt_tokens": _estimate_tokens(latest_text), "completion_tokens": _estimate_tokens(fail_msg), "total_tokens": _estimate_tokens(latest_text) + _estimate_tokens(fail_msg), "latency_ms": 0.0})
        return {
            "messages": [AIMessage(content=fail_msg)],
            "pending_completion": None,
            "token_usage_log": token_log[-30:],
            "flow_steps": steps,
            "last_intent": "completion_failed_mismatch",
        }

    current_status = str(tk.get("status") or "").strip()
    if current_status.lower() != "in progress":
        steps = _append_step(
            steps,
            "Ticket Status Gate",
            f"Blocked completion for {tk['ticket_id']} (status is '{current_status}', not 'In Progress')",
            confirmed_emp,
        )
        blocked_msg = (
            f"Ticket **`{tk['ticket_id']}`** is currently **`{current_status}`** and cannot be moved to **Done** yet. "
            "It must first be assigned and moved to **`In Progress`** before it can be marked **Done**."
        )
        token_log.append({"node": "deterministic_workflow", "model": settings.openai_model, "prompt_tokens": _estimate_tokens(latest_text), "completion_tokens": _estimate_tokens(blocked_msg), "total_tokens": _estimate_tokens(latest_text) + _estimate_tokens(blocked_msg), "latency_ms": 0.0})
        return {
            "messages": [AIMessage(content=blocked_msg)],
            "pending_completion": None,
            "token_usage_log": token_log[-30:],
            "flow_steps": steps,
            "last_intent": "ticket_complete_blocked_status",
        }

    pending_comp = {
        "stage": "awaiting_yes_no",
        "ticket_id": tk["ticket_id"],
        "confirmed_employee_id": confirmed_emp,
        "ticket_summary": tk,
    }
    confirm_prompt = (
        f"I verified ticket **`{tk['ticket_id']}`** for **`{confirmed_emp}`**:\n"
        f"- **Subject:** {tk['subject']}\n"
        f"- **Team & Priority:** {tk['support_team']} | {tk['priority']}\n"
        f"- **Current Status:** `{tk['status']}`\n"
        f"- **Ticket Link:** [{tk['ticket_id']}]({tk['jira_url']})\n\n"
        f"Would you like me to move ticket **`{tk['ticket_id']}`** to **Done**? (**YES** / **NO**)"
    )
    steps = _append_step(steps, "Completion Confirmation", f"Prompted YES/NO for {tk['ticket_id']}", confirmed_emp)
    token_log.append({"node": "deterministic_workflow", "model": settings.openai_model, "prompt_tokens": _estimate_tokens(latest_text), "completion_tokens": _estimate_tokens(confirm_prompt), "total_tokens": _estimate_tokens(latest_text) + _estimate_tokens(confirm_prompt), "latency_ms": 0.0})
    return {
        "messages": [AIMessage(content=confirm_prompt)],
        "pending_completion": pending_comp,
        "token_usage_log": token_log[-30:],
        "flow_steps": steps,
        "last_intent": "completion_awaiting_yes_no",
    }


def handle_completion_flow(
    *,
    latest_text: str,
    emp_id: str | None,
    pending_comp: dict[str, Any],
    is_post_tool_return: bool,
    steps: list[dict[str, Any]],
    tool_events: list[dict[str, Any]],
    token_log: list[dict[str, Any]],
) -> dict[str, Any] | None:
    if pending_comp:
        stage = pending_comp.get("stage")
        tid = pending_comp.get("ticket_id") or _extract_ticket_id(latest_text)
        confirmed_emp = emp_id or pending_comp.get("confirmed_employee_id")

        if stage == "awaiting_ids":
            if tid:
                pending_comp["ticket_id"] = tid
            if not pending_comp.get("ticket_id"):
                reply = (
                    "To move the ticket to **Done**, please provide the **Ticket ID** "
                    "(e.g., `CORPIT-1001` or `CORPHR-1001`)."
                )
                steps = _append_step(steps, "Completion Verification", "Requested Ticket ID", confirmed_emp)
                token_log.append({"node": "deterministic_workflow", "model": settings.openai_model, "prompt_tokens": _estimate_tokens(latest_text), "completion_tokens": _estimate_tokens(reply), "total_tokens": _estimate_tokens(latest_text) + _estimate_tokens(reply), "latency_ms": 0.0})
                return {
                    "messages": [AIMessage(content=reply)],
                    "pending_completion": pending_comp,
                    "token_usage_log": token_log[-30:],
                    "flow_steps": steps,
                    "last_intent": "completion_awaiting_ids",
                }
            return verify_and_prompt_completion(
                pending_comp["ticket_id"], confirmed_emp or "", latest_text, steps, token_log
            )

        if stage == "awaiting_yes_no":
            yn = _parse_yes_no(latest_text)
            if yn is False:
                cancel_msg = (
                    f"Understood—ticket **`{pending_comp['ticket_id']}`** was left unchanged. "
                    "Let me know whenever you're ready!"
                )
                steps = _append_step(steps, "Completion Cancelled", f"User declined Done for {pending_comp['ticket_id']}", confirmed_emp)
                token_log.append({"node": "deterministic_workflow", "model": settings.openai_model, "prompt_tokens": _estimate_tokens(latest_text), "completion_tokens": _estimate_tokens(cancel_msg), "total_tokens": _estimate_tokens(latest_text) + _estimate_tokens(cancel_msg), "latency_ms": 0.0})
                return {
                    "messages": [AIMessage(content=cancel_msg)],
                    "pending_completion": None,
                    "token_usage_log": token_log[-30:],
                    "flow_steps": steps,
                    "last_intent": "completion_cancelled",
                }
            if yn is True:
                raw_out = complete_ticket_tool.invoke({
                    "ticket_id": pending_comp["ticket_id"],
                    "employee_id": confirmed_emp,
                })
                parsed = json.loads(raw_out)
                tool_events.append({
                    "tool_name": "complete_ticket",
                    "tool_call_id": f"comp-{int(time.time() * 1000)}",
                    "payload": parsed,
                })
                step_detail = (
                    f"Moved {pending_comp['ticket_id']} to Done"
                    if parsed.get("completed")
                    else f"Blocked/failed Done transition for {pending_comp['ticket_id']}: {parsed.get('reason', 'error')}"
                )
                steps = _append_step(steps, "complete_ticket", step_detail, confirmed_emp)
                out_msg = parsed.get("message", f"Ticket `{pending_comp['ticket_id']}` moved to Done.")
                token_log.append({"node": "deterministic_workflow", "model": settings.openai_model, "prompt_tokens": _estimate_tokens(latest_text), "completion_tokens": _estimate_tokens(out_msg), "total_tokens": _estimate_tokens(latest_text) + _estimate_tokens(out_msg), "latency_ms": 0.0})
                return {
                    "messages": [AIMessage(content=out_msg)],
                    "pending_completion": None,
                    "tool_events": tool_events[-25:],
                    "token_usage_log": token_log[-30:],
                    "flow_steps": steps,
                    "last_intent": "completion_done" if parsed.get("completed") else "completion_blocked",
                }
            prompt = f"Please reply with **YES** or **NO** to confirm moving **`{pending_comp['ticket_id']}`** to **Done**."
            token_log.append({"node": "deterministic_workflow", "model": settings.openai_model, "prompt_tokens": _estimate_tokens(latest_text), "completion_tokens": _estimate_tokens(prompt), "total_tokens": _estimate_tokens(latest_text) + _estimate_tokens(prompt), "latency_ms": 0.0})
            return {
                "messages": [AIMessage(content=prompt)],
                "pending_completion": pending_comp,
                "token_usage_log": token_log[-30:],
                "flow_steps": steps,
                "last_intent": "completion_awaiting_yes_no",
            }

    if not is_post_tool_return and _is_completion_request(latest_text):
        tid = _extract_ticket_id(latest_text)
        if tid and emp_id:
            return verify_and_prompt_completion(tid, emp_id, latest_text, steps, token_log)

        if emp_id:
            joined, in_progress = _format_in_progress_tickets_for_user(emp_id)
            if len(in_progress) == 1:
                return verify_and_prompt_completion(
                    in_progress[0]["ticket_id"], emp_id, latest_text, steps, token_log
                )
        else:
            joined = "I can help move your ticket to **Done**. Please share the **Ticket ID** (e.g., `CORPIT-1001` or `CORPHR-1001`)."

        comp_state = {
            "stage": "awaiting_ids",
            "ticket_id": tid,
            "confirmed_employee_id": emp_id,
        }
        steps = _append_step(steps, "Completion Initiated", "Listed In Progress tickets for authenticated user", emp_id)
        token_log.append({"node": "deterministic_workflow", "model": settings.openai_model, "prompt_tokens": _estimate_tokens(latest_text), "completion_tokens": _estimate_tokens(joined), "total_tokens": _estimate_tokens(latest_text) + _estimate_tokens(joined), "latency_ms": 0.0})
        return {
            "messages": [AIMessage(content=joined)],
            "pending_completion": comp_state,
            "token_usage_log": token_log[-30:],
            "flow_steps": steps,
            "last_intent": "completion_start",
        }

    return None