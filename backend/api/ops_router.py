"""Health, KB viewer, logs, batch worker, analytics, and lifecycle routes."""

import os
import socket
from typing import Any
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import PlainTextResponse

from api.deps import is_manager_or_admin, is_org_wide_viewer
from api.schemas import HealthResponse, LifecycleRequest
from src.batch.batch_assigner import get_last_batch_report, run_batch_ticket_assignment
from src.client.jira_client import is_jira_configured
from src.config.config import settings
from src.database.db import get_ops_analytics, get_team_employee_ids
from src.knowledge.kb_viewer import list_kb_markdown_files, read_kb_document
from src.logging.logger import read_daily_logs
from src.security.auth import get_current_user
from src.workflows.lifecycle_service import run_lifecycle_workflow

router = APIRouter(tags=["System"])


def _is_mail_mcp_reachable(timeout: float = 0.5) -> bool:
    url = os.getenv("MAIL_MCP_URL", "http://127.0.0.1:8001")
    parsed = urlparse(url if "://" in url else f"http://{url}")
    host = parsed.hostname or "127.0.0.1"
    port = parsed.port or 8001
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


@router.get("/health", response_model=HealthResponse)
@router.get("/api/v1/health", response_model=HealthResponse)
def health_check() -> HealthResponse:
    mail_enabled = os.getenv("MAIL_ENABLED", "false").strip().lower() in {"1", "true", "yes", "on"}
    mail_reachable = _is_mail_mcp_reachable() if mail_enabled else False
    return HealthResponse(
        status="ok",
        jira_configured=is_jira_configured(),
        jira_enabled=settings.jira_enabled,
        embedded_batch_worker=settings.enable_embedded_batch_worker,
        mail_enabled=mail_enabled,
        mail_mcp_reachable=mail_reachable,
        smtp_configured=mail_reachable or bool(os.getenv("SMTP_USERNAME") and os.getenv("SMTP_PASSWORD")),
    )


@router.get("/api/v1/kb/docs", tags=["Knowledge Base"])
def get_kb_docs() -> list[str]:
    base = settings.kb_docs_dir.resolve()
    return [p.resolve().relative_to(base).as_posix() for p in list_kb_markdown_files()]


@router.get("/api/v1/kb/docs/{doc_path:path}", tags=["Knowledge Base"])
def get_kb_doc_content(doc_path: str) -> dict[str, Any]:
    doc = read_kb_document(doc_path)
    if not doc.get("found"):
        raise HTTPException(status_code=404, detail=doc.get("error") or "Document not found")
    return doc


@router.get("/api/v1/logs", response_class=PlainTextResponse, tags=["Observability"])
def get_daily_logs(
    employee_id: str | None = Query(default=None),
    date_str: str | None = Query(default=None, alias="date"),
    limit: int = Query(default=500, ge=1, le=2000),
    current_user: dict[str, Any] = Depends(get_current_user),
) -> str:
    if not is_manager_or_admin(current_user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only Managers or Admins can view operational logs.",
        )

    if is_org_wide_viewer(current_user):
        return read_daily_logs(settings.log_dir, date_str=date_str, employee_id_filter=employee_id or None, limit=limit)

    team_ids = [eid.upper() for eid in get_team_employee_ids(current_user["employee_id"], include_self=True)]
    if employee_id:
        requested = employee_id.strip().upper()
        if requested not in set(team_ids):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Employee '{requested}' is not in your reporting team.",
            )
        return read_daily_logs(settings.log_dir, date_str=date_str, employee_id_filter=requested, limit=limit)

    return read_daily_logs(settings.log_dir, date_str=date_str, employee_ids=team_ids, limit=limit)


@router.get("/api/v1/batch/status", tags=["Batch Worker"])
def get_batch_status(current_user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    return get_last_batch_report()


@router.post("/api/v1/batch/sweep", tags=["Batch Worker"])
def trigger_batch_sweep(current_user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    if not current_user.get("is_admin"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin privileges required to trigger a batch sweep.",
        )
    return run_batch_ticket_assignment()


@router.get("/api/v1/analytics/summary", tags=["Analytics"])
def analytics_summary(current_user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    if not is_manager_or_admin(current_user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only Managers or Admins can view operational analytics.",
        )
    if is_org_wide_viewer(current_user):
        return get_ops_analytics()
    team_scope = str(current_user.get("department") or "").strip().upper() or None
    team_ids = get_team_employee_ids(current_user["employee_id"], include_self=True)
    return get_ops_analytics(support_team=team_scope, allowed_employee_ids=team_ids)


@router.post("/api/v1/workflows/lifecycle", tags=["Lifecycle"])
def trigger_lifecycle_workflow(
    payload: LifecycleRequest,
    current_user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    is_hr = str(current_user.get("department") or "").strip().upper() == "HR"
    if not current_user.get("is_admin") and not is_hr:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only Admin or HR users can trigger onboarding/offboarding workflows.",
        )
    try:
        return run_lifecycle_workflow(
            action=payload.action,
            employee_id=payload.employee_id,
            effective_date=payload.effective_date,
            triggered_by=current_user["employee_id"],
            notes=payload.notes,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc