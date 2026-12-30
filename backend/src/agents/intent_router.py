"""Structured Pydantic intent router replacing brittle regex/keyword sprawl."""

from typing import Literal

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_core.runnables import RunnableConfig
from pydantic import BaseModel, Field

from src.model.llm_factory import get_resilient_llm
from src.security.pii_guard import pii_redactor

IntentType = Literal[
    "policy_lookup",      # Informational policy/KB Q&A (e.g., "VPN policy", "leave policy") -> NO ticket prompt
    "incident_report",    # Active failure/problem (e.g., "VPN dropping on macOS") -> KB-first + YES/NO escalation
    "ticket_create",      # Explicit request to open/create/raise a ticket
    "ticket_lookup",      # Checking own/assigned/created tickets or status
    "ticket_close",       # Marking a ticket Done/Closed/Resolved
    "employee_lookup",    # Directory/contact lookup (phone, email, role, EMP ID)
    "email_send",         # Sending or drafting an email
    "self_service",       # Leave balance, apply leave, expense claim, HR letter, approval status
    "approval_action",    # Approving or rejecting an APR-* request
    "lifecycle_action",   # Onboarding or offboarding workflow
    "general",            # Greetings, follow-ups, or ambiguous messages
]


class RouteDecision(BaseModel):
    intent: IntentType = Field(..., description="Primary user intent.")
    confidence: float = Field(..., ge=0.0, le=1.0, description="Confidence score 0..1.")
    reasoning: str = Field(default="", description="Brief 1-sentence justification.")


_ROUTER_SYSTEM_PROMPT = """You are the intent classifier for NexusOps-AI (IT & HR Operations Assistant).
Classify the user's LATEST message into exactly one intent:
- policy_lookup: Asking about rules, guidelines, handbooks, or policies (e.g. "VPN policy", "leave policy") with NO active failure.
- incident_report: Reporting something broken, failing, blocked, inaccessible, or throwing an error (e.g. "VPN not working", "Okta locked out").
- ticket_create: Explicitly asking to create/raise/open a support ticket.
- ticket_lookup: Asking to view, list, or check status of tickets (e.g. "my tickets", "assigned to me").
- ticket_close: Asking to close, resolve, complete, or mark a ticket as Done.
- employee_lookup: Asking for employee details, contact info, role, or department.
- email_send: Asking to send, draft, or compose an email.
- self_service: Checking leave balance, applying for leave, claiming/submitting expenses, requesting an HR letter, or checking approval status.
- approval_action: Approving or rejecting a pending approval request (e.g. "Approve APR-1").
- lifecycle_action: Starting/triggering onboarding or offboarding for an employee.
- general: Anything else (greetings, clarifications, casual follow-ups).
"""


def classify_intent(
    latest_text: str,
    last_ai_text: str = "",
    config: RunnableConfig | None = None,
) -> RouteDecision | None:
    """Classifies the latest user message into a structured RouteDecision; returns None on error."""
    txt = (latest_text or "").strip()
    if not txt:
        return None

    redacted_user = pii_redactor.redact(txt).redacted_text
    context_block = f"Previous assistant message (truncated): {last_ai_text[:300]}\n" if last_ai_text else ""

    try:
        router_llm = get_resilient_llm(temperature=0.0).with_structured_output(RouteDecision)
        return router_llm.invoke(
            [
                SystemMessage(content=_ROUTER_SYSTEM_PROMPT),
                HumanMessage(content=f"{context_block}Latest user message: {redacted_user}"),
            ],
            config=config,
        )
    except Exception:
        return None