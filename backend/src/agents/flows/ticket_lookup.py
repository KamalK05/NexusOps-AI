"""FLOW A2: Assigned/created tickets lookup and employee profile lookup."""

import json
import time
from typing import Any

from langchain_core.messages import AIMessage

from src.agents.helpers import (
    _append_step,
    _estimate_tokens,
    _extract_employee_id,
    _extract_ticket_id,
    _is_assigned_tickets_request,
    _is_employee_details_request,
)
from src.config.config import settings
from src.database.db import get_employee, lookup_tickets
from src.tools import employee_lookup_tool


def handle_assigned_lookup(
    *,
    latest_text: str,
    emp_id: str | None,
    pending_lookup: dict[str, Any],
    is_post_tool_return: bool,
    steps: list[dict[str, Any]],
    tool_events: list[dict[str, Any]],
    token_log: list[dict[str, Any]],
) -> dict[str, Any] | None:
    if is_post_tool_return or not (
        pending_lookup or (_is_assigned_tickets_request(latest_text) and not _extract_ticket_id(latest_text))
    ):
        return None

    target_lookup_emp = _extract_employee_id(latest_text) or emp_id
    emp_rec = get_employee(target_lookup_emp) if target_lookup_emp else None
    if not emp_rec:
        steps = _append_step(steps, "Ticket Lookup Verification", f"Invalid Employee ID {target_lookup_emp}", target_lookup_emp)
        return {
            "messages": [
                AIMessage(content=f"Employee ID **`{target_lookup_emp}`** was not found. Please provide a valid Employee ID.")
            ],
            "pending_assigned_lookup": {"stage": "awaiting_employee_id", "initial_query": latest_text},
            "flow_steps": steps,
            "last_intent": "assigned_lookup_invalid_employee_id",
        }

    low_text = f"{pending_lookup.get('initial_query') or ''} {latest_text}".lower().strip()

    include_created = any(
        p in low_text
        for p in (
            "created by me", "raised by me", "logged by me", "reported by me",
            "requested by me", "opened by me", "submitted by me", "my tickets",
            "or created", "and created", "or raised", "and raised",
            "or reported", "and reported", "or requested", "and requested",
        )
    )

    assigned_tickets = lookup_tickets(assigned_to=target_lookup_emp)
    if include_created:
        created_tickets = lookup_tickets(employee_id=target_lookup_emp)
        seen_ids: set[str] = set()
        merged: list[dict[str, Any]] = []
        for tk in assigned_tickets + created_tickets:
            tid = str(tk.get("ticket_id") or "")
            if tid and tid in seen_ids:
                continue
            if tid:
                seen_ids.add(tid)
            merged.append(tk)
        assigned_tickets = merged

    exclude_done = any(
        p in low_text
        for p in (
            "not marked as done", "not done", "not closed", "not completed",
            "non completed", "non-completed", "incomplete", "excluding done",
            "exclude done", "without done", "open only", "open tickets",
            "open ticket", "still open", "pending tickets", "pending ticket",
            "in progress only", "unresolved",
        )
    )
    if exclude_done:
        assigned_tickets = [
            tk for tk in assigned_tickets
            if str(tk.get("status") or "").strip().lower() not in {"done", "closed", "completed", "resolved"}
        ]
    elif "in progress" in low_text:
        assigned_tickets = [
            tk for tk in assigned_tickets
            if str(tk.get("status") or "").strip().lower() == "in progress"
        ]

    lookup_mode = "assigned_or_created" if include_created else "assigned_to"
    scope_label = "assigned to or created by" if include_created else "assigned to"

    tool_events.append({
        "tool_name": "ticket_lookup",
        "tool_call_id": f"lookup-assigned-{int(time.time() * 1000)}",
        "payload": {
            "found": len(assigned_tickets) > 0,
            "lookup_mode": lookup_mode,
            "employee": emp_rec,
            "tickets": assigned_tickets,
        },
    })
    steps = _append_step(
        steps,
        "ticket_lookup",
        f"Fetched {len(assigned_tickets)} ticket(s) {scope_label} {target_lookup_emp}",
        target_lookup_emp,
    )

    filter_note = (
        " (excluding **Done**)" if exclude_done
        else (" (**In Progress** only)" if "in progress" in low_text else "")
    )
    if not assigned_tickets:
        msg = f"No matching tickets{filter_note} are currently {scope_label} Employee ID **`{target_lookup_emp}`** ({emp_rec['full_name']})."
    else:
        lines = [
            f"Here are the tickets{filter_note} {scope_label} Employee ID **`{target_lookup_emp}`** ({emp_rec['full_name']}):"
        ]
        for idx, tk in enumerate(assigned_tickets, 1):
            lines.append(
                f"{idx}. **Ticket ID:** [{tk['ticket_id']}]({tk['jira_url']})\n"
                f"   - **Support Team:** {tk['support_team']}\n"
                f"   - **Priority:** {tk['priority']}\n"
                f"   - **Subject:** {tk['subject']}\n"
                f"   - **Status:** {tk['status']}\n"
                f"   - **Assigned To:** {tk.get('assignee_name') or 'Unassigned'} ({tk.get('assigned_to') or 'N/A'})"
            )
        msg = "\n".join(lines)

    token_log.append({
        "node": "deterministic_workflow",
        "model": settings.openai_model,
        "prompt_tokens": _estimate_tokens(latest_text),
        "completion_tokens": _estimate_tokens(msg),
        "total_tokens": _estimate_tokens(latest_text) + _estimate_tokens(msg),
        "latency_ms": 0.0,
    })
    return {
        "messages": [AIMessage(content=msg)],
        "pending_assigned_lookup": None,
        "tool_events": tool_events[-25:],
        "token_usage_log": token_log[-30:],
        "flow_steps": steps,
        "last_intent": "assigned_tickets_fetched",
    }


def handle_employee_lookup(
    *,
    latest_text: str,
    emp_id: str | None,
    is_post_tool_return: bool,
    is_email_flow_active: bool,
    steps: list[dict[str, Any]],
    tool_events: list[dict[str, Any]],
) -> dict[str, Any] | None:
    if (
        is_post_tool_return
        or is_email_flow_active
        or not _is_employee_details_request(latest_text)
        or _extract_ticket_id(latest_text)
    ):
        return None

    target_emp = _extract_employee_id(latest_text) or emp_id
    raw_emp = employee_lookup_tool.invoke({"employee_id": target_emp})
    parsed_emp = json.loads(raw_emp)
    tool_events.append({
        "tool_name": "employee_lookup",
        "tool_call_id": f"emp-{int(time.time() * 1000)}",
        "payload": parsed_emp,
    })
    steps = _append_step(steps, "employee_lookup", f"Fetched SQLite profile for {target_emp}", emp_id)
    if not parsed_emp.get("found"):
        msg = parsed_emp.get("message") or f"Employee ID **`{target_emp}`** was not found in the database."
    else:
        e = parsed_emp["employee"]
        msg = (
            f"Here are the employee details from the database for **`{e['employee_id']}`**:\n"
            f"- **Full Name:** {e['full_name']}\n"
            f"- **Email:** {e['email']}\n"
            f"- **Phone Number:** {e.get('phone_number') or 'N/A'}\n"
            f"- **Address:** {e.get('address') or 'N/A'}\n"
            f"- **Department & Role:** {e['department']} — {e['role_title']}\n"
            f"- **Office Location:** {e['location']}\n"
            f"- **Support Specialist:** {'Yes' if e.get('is_support_agent') else 'No'} | "
            f"**Working Today:** {'Yes' if e.get('is_working_today') else 'No'}"
        )
    return {
        "messages": [AIMessage(content=msg)],
        "tool_events": tool_events[-25:],
        "flow_steps": steps,
        "last_intent": "employee_lookup_completed",
    }