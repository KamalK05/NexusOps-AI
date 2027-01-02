"""HiTL approval routes."""

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status

from api.deps import is_manager_or_admin
from api.schemas import CreateApprovalRequest, DecideApprovalRequest
from src.database.db import get_employee, list_approvals
from src.security.auth import get_current_user
from src.workflows.approval_service import resolve_approval, submit_approval

router = APIRouter(prefix="/api/v1/approvals", tags=["Approvals"])


@router.get("")
def get_approvals(
    scope: str = Query(default="all", description="'pending_for_me', 'my_requests', or 'all'"),
    status_filter: str | None = Query(default=None, alias="status"),
    current_user: dict[str, Any] = Depends(get_current_user),
) -> list[dict[str, Any]]:
    """Lists HiTL approval requests scoped to the authenticated user (admins can view all)."""
    me = current_user["employee_id"]
    if scope == "pending_for_me":
        return list_approvals(approver_id=me, status=status_filter or "PENDING")
    if scope == "my_requests":
        return list_approvals(requester_id=me, status=status_filter)
    if current_user.get("is_admin"):
        return list_approvals(status=status_filter)
    seen: dict[str, dict[str, Any]] = {}
    for item in list_approvals(approver_id=me, status=status_filter) + list_approvals(
        requester_id=me, status=status_filter
    ):
        seen[item["approval_id"]] = item
    return sorted(seen.values(), key=lambda x: x.get("created_at", ""), reverse=True)


@router.post("")
def create_approval(
    payload: CreateApprovalRequest,
    current_user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    """Creates a PENDING approval request and emails the designated approver via mail-mcp."""
    if not get_employee(payload.approver_id):
        raise HTTPException(status_code=404, detail=f"Approver '{payload.approver_id}' not found.")
    return submit_approval(
        requester_id=current_user["employee_id"],
        approver_id=payload.approver_id,
        request_type=payload.request_type,
        title=payload.title,
        justification=payload.justification,
        payload=payload.payload,
    )


@router.post("/{approval_id}/decide")
def decide_approval(
    approval_id: str,
    payload: DecideApprovalRequest,
    current_user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    """Approves or rejects a PENDING request (Managers & Admins only)."""
    if not is_manager_or_admin(current_user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only Managers or Admins can approve or reject requests.",
        )
    try:
        return resolve_approval(
            approval_id=approval_id,
            approver_id=current_user["employee_id"],
            decision=payload.decision,
            comment=payload.comment,
        )
    except ValueError as exc:
        msg = str(exc)
        code = 403 if "not authorized" in msg.lower() else (404 if "not found" in msg.lower() else 400)
        raise HTTPException(status_code=code, detail=msg) from exc