"""LangChain tool wrapper for HR Onboarding & Offboarding lifecycle workflows."""

from langchain_core.tools import tool
from pydantic import BaseModel, Field

from src.workflows.lifecycle_service import run_lifecycle_workflow


class LifecycleWorkflowInput(BaseModel):
    action: str = Field(..., description="'ONBOARDING' or 'OFFBOARDING'")
    employee_id: str = Field(..., description="Target employee ID, e.g. 'EMP0001'")
    effective_date: str = Field(..., description="YYYY-MM-DD start date or last working day")
    notes: str = Field(default="", description="Optional HR notes")


@tool("trigger_lifecycle_workflow", args_schema=LifecycleWorkflowInput)
def trigger_lifecycle_workflow_tool(
    action: str,
    employee_id: str,
    effective_date: str,
    notes: str = "",
) -> dict:
    """Starts an HR Onboarding or Offboarding workflow, creating parallel CORPIT-/CORPHR- tickets and sending a lifecycle email via mail-mcp."""
    try:
        return run_lifecycle_workflow(
            action=action,
            employee_id=employee_id,
            effective_date=effective_date,
            triggered_by="CHAT_AGENT",
            notes=notes,
        )
    except ValueError as exc:
        return {"error": str(exc)}