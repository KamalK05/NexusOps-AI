"""LangChain tools for listing and deciding HiTL approvals."""

from langchain_core.tools import tool
from pydantic import BaseModel, Field

from src.database.db import list_approvals
from src.workflows.approval_service import resolve_approval


class ApprovalListInput(BaseModel):
    scope: str = Field(
        default="pending_for_me",
        description="'pending_for_me', 'my_requests', or 'all'",
    )
    approver_id: str | None = Field(default=None, description="Approver employee ID")
    requester_id: str | None = Field(default=None, description="Requester employee ID")
    status: str | None = Field(default=None, description="Optional status filter: PENDING, APPROVED, REJECTED")


class ApprovalDecideInput(BaseModel):
    approval_id: str = Field(..., description="Approval ID, e.g. 'APR-1'")
    approver_id: str = Field(..., description="Authenticated approver employee ID")
    decision: str = Field(..., description="'APPROVED' or 'REJECTED'")
    comment: str = Field(default="", description="Optional decision comment")


@tool("list_approvals", args_schema=ApprovalListInput)
def list_approvals_tool(
    scope: str = "pending_for_me",
    approver_id: str | None = None,
    requester_id: str | None = None,
    status: str | None = None,
) -> list[dict]:
    """Lists HiTL approval requests from SQLite."""
    if scope == "pending_for_me" and approver_id:
        return list_approvals(approver_id=approver_id, status=status or "PENDING")
    if scope == "my_requests" and requester_id:
        return list_approvals(requester_id=requester_id, status=status)
    return list_approvals(status=status)


@tool("decide_approval", args_schema=ApprovalDecideInput)
def decide_approval_tool(
    approval_id: str,
    approver_id: str,
    decision: str,
    comment: str = "",
) -> dict:
    """Approves or rejects a PENDING HiTL approval request and creates a ticket if APPROVED. Managers/Admins only."""
    try:
        return resolve_approval(
            approval_id=approval_id,
            approver_id=approver_id,
            decision=decision,
            comment=comment,
        )
    except ValueError as exc:
        return {"error": str(exc)}