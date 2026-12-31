"""Pydantic request and response schemas for the IT & HR Operations Assistant REST API."""

from typing import Any, Literal, Optional
from pydantic import BaseModel, Field


class ChatRequest(BaseModel):
    """Payload for sending a user message to a LangGraph conversation thread."""

    thread_id: str = Field(..., min_length=1, description="Conversation thread identifier")
    message: str = Field(..., min_length=1, description="User natural-language prompt")
    employee_id: str | None = Field(default=None, description="Optional known employee ID context")


class TokenSummary(BaseModel):
    """Aggregated token consumption for a single chat turn."""

    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0


class ChatResponse(BaseModel):
    """Structured response returned after executing one LangGraph turn."""

    thread_id: str
    reply: str
    employee_id: str | None = None
    last_intent: str | None = None
    last_created_ticket: dict[str, Any] | None = None
    tools_used: list[str] = Field(default_factory=list)
    token_usage: TokenSummary
    token_info: TokenSummary
    evidence: list[dict[str, Any]] = Field(default_factory=list)
    new_tool_events: list[dict[str, Any]] = Field(default_factory=list)
    flow_steps: list[dict[str, Any]] = Field(default_factory=list)


class SessionStateResponse(BaseModel):
    """Hydrated conversation state snapshot for a given thread_id."""

    thread_id: str
    chat_history: list[dict[str, Any]] = Field(default_factory=list)
    last_tool_events: list[dict[str, Any]] = Field(default_factory=list)
    token_usage_log: list[dict[str, Any]] = Field(default_factory=list)
    flow_steps: list[dict[str, Any]] = Field(default_factory=list)
    last_created_ticket: dict[str, Any] | None = None
    known_employee_id: str = "EMP0001"


class AssignTicketRequest(BaseModel):
    """Payload for manually assigning a ticket to an IT or HR specialist."""

    assignee_id: str = Field(..., min_length=1, description="Target specialist Employee ID (e.g., EMP0002)")
    reason: str | None = Field(default=None, description="Optional assignment audit note")


class HealthResponse(BaseModel):
    """Service health and integration status payload."""
    status: str
    jira_configured: bool = False
    jira_enabled: bool = False
    embedded_batch_worker: bool = False
    mail_enabled: bool = False
    mail_mcp_reachable: bool = False
    smtp_configured: bool = False

class LoginRequest(BaseModel):
    """Payload for authenticating with Employee ID and password."""

    employee_id: str = Field(..., min_length=1, description="Employee ID (e.g., EMP0001)")
    password: str = Field(..., min_length=1, description="Account password")


class AuthUser(BaseModel):
    """Authenticated employee profile returned to the UI."""

    employee_id: str
    full_name: str
    email: str | None = None
    department: str | None = None
    role_title: str | None = None
    location: str | None = None
    gender: str = "other"
    is_support_agent: int = 0
    is_admin: int = 0


class LoginResponse(BaseModel):
    """JWT access token and user profile returned on successful login."""

    access_token: str
    token_type: str = "bearer"
    user: AuthUser

class CreateApprovalRequest(BaseModel):
    """Payload for submitting a new HiTL approval request."""

    approver_id: str = Field(default="ADMIN001", min_length=1, description="Designated approver Employee ID")
    request_type: str = Field(..., min_length=1, description="e.g., HARDWARE_UPGRADE, JIT_ACCESS, LEAVE_EXCEPTION")
    title: str = Field(..., min_length=2, max_length=160)
    justification: str = Field(..., min_length=2, max_length=2000)
    payload: dict[str, Any] = Field(default_factory=dict, description="Optional ticket/action metadata")


class DecideApprovalRequest(BaseModel):
    """Payload for approving or rejecting a pending approval request."""

    decision: str = Field(..., description="'APPROVED' or 'REJECTED'")
    comment: str = Field(default="", description="Optional decision comment")


class LifecycleRequest(BaseModel):
    """Payload for triggering an onboarding or offboarding fan-out workflow."""

    action: str = Field(..., description="'ONBOARDING' or 'OFFBOARDING'")
    employee_id: str = Field(..., min_length=1, description="Target Employee ID")
    effective_date: str = Field(..., min_length=1, description="YYYY-MM-DD start or last working day")
    notes: str = Field(default="", description="Optional HR notes")


class FeedbackRequest(BaseModel):
    thread_id: str
    message_index: Optional[int] = None
    user_query: str = Field(..., min_length=1)
    assistant_response: str = Field(..., min_length=1)
    last_intent: Optional[str] = None
    rating: Literal[-1, 1]
    comment: Optional[str] = None