"""LangChain tools for employee self-service leave, expense, and HR letter requests."""

from datetime import date

from langchain_core.tools import tool
from pydantic import BaseModel, Field

from src.database.db import (
    count_business_days,
    create_ticket_record,
    find_duplicate_ticket,
    find_overlapping_leave_request,
    get_leave_balances,
    get_manager_id,
    get_pending_leave_days,
    normalize_leave_type,
)
from src.workflows.approval_service import submit_approval


class LeaveRequestInput(BaseModel):
    employee_id: str = Field(..., description="Authenticated requester employee ID")
    leave_type: str = Field(..., description="e.g., Casual Leave, Sick Leave, Earned Leave, WFH")
    start_date: str = Field(..., description="YYYY-MM-DD")
    end_date: str | None = Field(
        default=None,
        description="YYYY-MM-DD (defaults to start_date for single-day leave)",
    )
    reason: str = Field(..., description="Brief reason for leave")


class ExpenseRequestInput(BaseModel):
    employee_id: str = Field(..., description="Authenticated requester employee ID")
    amount: float = Field(..., gt=0, description="Total reimbursement amount")
    currency: str = Field(default="INR", description="Currency code, e.g., INR, USD")
    category: str = Field(..., description="e.g., Travel, Internet, Hardware, Client Meal")
    expense_date: str = Field(..., description="YYYY-MM-DD")
    description: str = Field(..., description="Expense details and justification")


class HrLetterRequestInput(BaseModel):
    employee_id: str = Field(..., description="Authenticated requester employee ID")
    letter_type: str = Field(..., description="e.g., Employment Verification, Salary Certificate, Address Proof, NOC")
    purpose: str = Field(default="Official use", description="Reason/recipient for the letter")


class LeaveBalanceInput(BaseModel):
    employee_id: str = Field(..., description="Authenticated employee ID")
    year: int | None = Field(default=None, description="Calendar year (defaults to current year)")


@tool("submit_leave_request", args_schema=LeaveRequestInput)
def submit_leave_request_tool(
    employee_id: str,
    leave_type: str,
    start_date: str,
    end_date: str | None = None,
    reason: str = "",
) -> dict:
    """Submits a leave request for approval by the employee's primary manager."""
    clean_start = start_date.strip()
    effective_end_date = (end_date or clean_start).strip()

    overlap = find_overlapping_leave_request(
        employee_id=employee_id,
        start_date=clean_start,
        end_date=effective_end_date,
    )
    if overlap:
        working_days = count_business_days(clean_start, effective_end_date)
        return {
            "submitted": False,
            "conflict": True,
            "existing_approval": overlap,
            "requested_working_days": working_days,
            "message": (
                f"Cannot submit: you already have a {overlap['status']} leave request "
                f"({overlap['approval_id']}: {overlap['start_date']} to {overlap['end_date']}) "
                f"overlapping {clean_start} to {effective_end_date}. "
                f"You cannot apply for overlapping dates while a request is PENDING or APPROVED. "
                f"Please choose non-overlapping dates (or ask your manager to reject/cancel {overlap['approval_id']} first)."
            ),
        }

    working_days = count_business_days(clean_start, effective_end_date)
    leave_year = date.fromisoformat(clean_start).year
    code = normalize_leave_type(leave_type)
    balances = get_leave_balances(employee_id=employee_id, year=leave_year)
    current_bal = float(
        next((b["remaining_days"] for b in balances if b["leave_type"] == code), 0.0)
    )
    already_pending_days = get_pending_leave_days(
        employee_id=employee_id,
        year=leave_year,
        leave_type=code,
    )
    effective_available = round(current_bal - already_pending_days, 2)

    if working_days > effective_available:
        return {
            "submitted": False,
            "insufficient_balance": True,
            "year": leave_year,
            "leave_type_code": code,
            "current_remaining_days": current_bal,
            "already_pending_days": already_pending_days,
            "effective_available_days": effective_available,
            "requested_working_days": working_days,
            "message": (
                f"Cannot submit: you requested {working_days:g} working day(s) of {code} ({leave_year}), "
                f"but only {effective_available:g} day(s) are available "
                f"({current_bal:g} remaining minus {already_pending_days:g} already in PENDING requests)."
            ),
        }

    manager_id = get_manager_id(employee_id) or "ADMIN001"
    record = submit_approval(
        requester_id=employee_id,
        approver_id=manager_id,
        request_type="LEAVE_REQUEST",
        title=f"{leave_type}: {clean_start} to {effective_end_date} ({working_days:g} working day(s))",
        justification=reason,
        payload={
            "support_team": "HR",
            "category": "Leave Request",
            "priority": "Medium",
            "leave_type": leave_type,
            "start_date": clean_start,
            "end_date": effective_end_date,
            "working_days": working_days,
        },
    )

    projected_remaining = round(effective_available - working_days, 2)
    return {
        "submitted": True,
        "approval_id": record["approval_id"],
        "approver_id": manager_id,
        "status": record["status"],
        "working_days": working_days,
        "year": leave_year,
        "leave_type_code": code,
        "current_remaining_days": current_bal,
        "already_pending_days_before_this": already_pending_days,
        "projected_remaining_after_all_approvals": projected_remaining,
        "note": (
            f"No days have been deducted yet because status is PENDING. "
            f"Current {code} ({leave_year}) balance is {current_bal:g} day(s), "
            f"with {already_pending_days:g} day(s) already pending in other requests. "
            f"If all pending requests (including this {working_days:g} day(s)) are approved, "
            f"your remaining balance will be {projected_remaining:g} day(s)."
        ),
        "balances": balances,
        "request_type": "LEAVE_REQUEST",
    }


@tool("submit_expense_request", args_schema=ExpenseRequestInput)
def submit_expense_request_tool(
    employee_id: str,
    amount: float,
    category: str,
    expense_date: str,
    description: str,
    currency: str = "INR",
) -> dict:
    """Submits an expense reimbursement claim for approval by the employee's primary manager."""
    manager_id = get_manager_id(employee_id) or "ADMIN001"
    record = submit_approval(
        requester_id=employee_id,
        approver_id=manager_id,
        request_type="EXPENSE_CLAIM",
        title=f"Expense ({category}): {currency} {amount:.2f} on {expense_date}",
        justification=description,
        payload={
            "support_team": "HR",
            "category": "Expense Reimbursement",
            "priority": "Medium",
            "amount": amount,
            "currency": currency,
            "expense_category": category,
            "expense_date": expense_date,
        },
    )
    return {
        "submitted": True,
        "approval_id": record["approval_id"],
        "approver_id": manager_id,
        "status": record["status"],
        "request_type": "EXPENSE_CLAIM",
    }


@tool("request_hr_letter", args_schema=HrLetterRequestInput)
def request_hr_letter_tool(
    employee_id: str,
    letter_type: str,
    purpose: str = "Official use",
) -> dict:
    """Creates a CORPHR ticket directly for an official HR letter (no manager approval required)."""
    subject = f"HR Letter Request: {letter_type}"
    existing = find_duplicate_ticket(
        employee_id=employee_id,
        support_team="HR",
        category="HR Letter",
        subject=subject,
    )
    if existing:
        return {
            "created": False,
            "duplicate": True,
            "ticket_id": existing["ticket_id"],
            "jira_url": existing["jira_url"],
            "ticket": existing,
            "message": f"An active ticket ({existing['ticket_id']}) for '{letter_type}' already exists ({existing['status']}).",
        }

    ticket = create_ticket_record(
        employee_id=employee_id,
        support_team="HR",
        category="HR Letter",
        priority="Medium",
        subject=subject,
        description=f"Requested Letter Type: {letter_type}\nPurpose: {purpose}",
    )
    return {
        "created": True,
        "duplicate": False,
        "ticket_id": ticket["ticket_id"],
        "jira_url": ticket["jira_url"],
        "ticket": ticket,
        "request_type": "HR_LETTER",
    }


@tool("check_leave_balance", args_schema=LeaveBalanceInput)
def check_leave_balance_tool(employee_id: str, year: int | None = None) -> dict:
    """Returns the employee's remaining Privilege (PL) and Casual & Sick (CSL) leave balances."""
    balances = get_leave_balances(employee_id=employee_id, year=year)
    return {"employee_id": employee_id, "balances": balances}