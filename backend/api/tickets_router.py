"""Ticket querying, Jira-guarded assignment, and employee directory routes."""

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query

from api.schemas import AssignTicketRequest
from src.client.jira_client import (
    assign_jira_issue,
    find_jira_user_account_id,
    is_jira_configured,
    transition_jira_issue,
)
from src.config.config import settings
from src.database.db import assign_ticket_to_employee, get_employee, list_employees, lookup_tickets
from src.security.auth import get_current_user

router = APIRouter(prefix="/api/v1", tags=["Tickets"])


@router.get("/tickets")
def get_tickets(
    ticket_id: str | None = Query(default=None),
    employee_id: str | None = Query(default=None),
    assigned_to: str | None = Query(default=None),
    support_team: str | None = Query(default=None),
    project: str | None = Query(default=None),
    status: str | None = Query(default=None),
    unassigned_only: bool = Query(default=False),
    current_user: dict[str, Any] = Depends(get_current_user),
) -> list[dict[str, Any]]:
    """Queries IT (CORPIT-*) and HR (CORPHR-*) tickets from SQLite."""
    resolved_team = support_team
    if not resolved_team and project:
        proj_upper = project.strip().upper()
        if proj_upper == "CORPIT":
            resolved_team = "IT"
        elif proj_upper == "CORPHR":
            resolved_team = "HR"

    tickets = lookup_tickets(
        ticket_id=ticket_id,
        employee_id=employee_id,
        assigned_to=assigned_to,
        support_team=resolved_team,
        unassigned_only=unassigned_only,
    )
    if not current_user.get("is_admin"):
        me = current_user["employee_id"]
        tickets = [
            t for t in tickets
            if t.get("employee_id") == me or t.get("assigned_to") == me
        ]
    if status:
        normalized_status = status.strip().lower()
        tickets = [
            t for t in tickets
            if str(t.get("status", "")).strip().lower() == normalized_status
        ]
    return tickets


@router.patch("/tickets/{ticket_id}/assign")
def assign_ticket(
    ticket_id: str,
    payload: AssignTicketRequest,
    current_user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    """Assigns a ticket in JIRA (if enabled) and transitions SQLite status to In Progress."""
    matches = lookup_tickets(ticket_id=ticket_id)
    if not matches:
        raise HTTPException(status_code=404, detail=f"Ticket '{ticket_id}' not found.")
    agent = get_employee(payload.assignee_id)
    if not agent:
        raise HTTPException(status_code=404, detail=f"Employee '{payload.assignee_id}' not found.")

    tk = matches[0]
    jira_key = (tk.get("jira_issue_key") or tk["ticket_id"]).strip().upper()
    if settings.jira_enabled and is_jira_configured() and jira_key:
        account_id = (agent.get("jira_account_id") or "").strip()
        if not account_id:
            account_id = (
                find_jira_user_account_id(agent.get("email", ""))
                or find_jira_user_account_id(agent.get("full_name", ""))
                or ""
            )
        assign_res = assign_jira_issue(
            jira_key,
            account_id or None,
            ticket_id=tk["ticket_id"],
            employee_id=current_user["employee_id"],
        )
        if assign_res.get("error"):
            raise HTTPException(status_code=502, detail=f"JIRA assignment failed: {assign_res['error']}")

        trans_res = transition_jira_issue(
            jira_key,
            "In Progress",
            ticket_id=tk["ticket_id"],
            employee_id=current_user["employee_id"],
        )
        if not trans_res.get("updated"):
            raise HTTPException(
                status_code=502,
                detail=f"JIRA transition to 'In Progress' failed: {trans_res.get('error') or trans_res.get('reason')}",
            )

    try:
        reason = payload.reason or f"Assigned via API by {current_user['employee_id']} to {payload.assignee_id}"
        return assign_ticket_to_employee(ticket_id=ticket_id, assignee_id=payload.assignee_id, reason=reason)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/employees", tags=["Employees"])
def get_employees(
    current_user: dict[str, Any] = Depends(get_current_user),
) -> list[dict[str, Any]]:
    """Lists all employees along with active workload counts and working-today status."""
    return list_employees()