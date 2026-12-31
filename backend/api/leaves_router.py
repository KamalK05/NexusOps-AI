"""Leave balances and personal leave request history routes."""

from datetime import date
from typing import Any

from fastapi import APIRouter, Depends, Query

from src.database.db import (
    get_leave_balances,
    get_pending_leave_days,
    list_approvals,
)
from src.security.auth import get_current_user

router = APIRouter(prefix="/api/v1/leaves", tags=["Leaves"])


@router.get("/balances")
def get_my_leave_balances(
    year: int | None = Query(default=None),
    current_user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    """Return leave balances with pending-day holds and effective availability."""
    target_year = year or date.today().year
    emp_id = current_user["employee_id"]
    balances = get_leave_balances(employee_id=emp_id, year=target_year)

    enriched: list[dict[str, Any]] = []
    for item in balances:
        leave_type = str(item.get("leave_type") or "")
        remaining = float(item.get("remaining_days") or 0.0)
        pending = float(
            get_pending_leave_days(
                employee_id=emp_id,
                year=target_year,
                leave_type=leave_type,
            )
        )
        enriched.append(
            {
                **item,
                "pending_days": pending,
                "effective_available_days": round(max(0.0, remaining - pending), 2),
            }
        )

    return {"year": target_year, "balances": enriched}


@router.get("/requests")
def get_my_leave_requests(
    current_user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    """Return the authenticated user's leave approval requests."""
    emp_id = current_user["employee_id"]
    rows = list_approvals(requester_id=emp_id, status="all")
    leave_rows = [r for r in rows if r.get("request_type") == "LEAVE_REQUEST"]
    return {"items": leave_rows}