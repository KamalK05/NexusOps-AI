"""Pydantic request and response schemas for the IT & HR Operations Assistant REST API."""

from typing import Any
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