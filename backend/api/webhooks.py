"""Inbound Jira Cloud webhook endpoint with secret verification and atomic SQLite sync."""

import hashlib
import hmac
import os
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request, status

from src.config.config import settings
from src.database.jira_sync import apply_jira_webhook_atomic
from src.logging.logger import get_logger

router = APIRouter(prefix="/api/v1/webhooks", tags=["Webhooks"])
logger = get_logger("it_ops.jira_webhook", settings.log_dir, settings.log_level)


def _verify_webhook_secret(
    raw_body: bytes,
    request: Request,
    token_param: str | None,
) -> None:
    expected = (os.getenv("JIRA_WEBHOOK_SECRET") or "").strip()
    if not expected:
        # Allow unsigned calls only if explicitly no secret is configured (e.g. local dev)
        return

    # 1. Jira Cloud HMAC-SHA256 header (X-Hub-Signature: sha256=...)
    sig_header = (request.headers.get("x-hub-signature") or "").strip()
    if sig_header.startswith("sha256="):
        received_sig = sig_header.split("sha256=", 1)[1].strip()
        computed = hmac.new(expected.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
        if hmac.compare_digest(computed, received_sig):
            return

    # 2. Direct shared secret header (X-Jira-Webhook-Secret)
    secret_header = (request.headers.get("x-jira-webhook-secret") or "").strip()
    if secret_header and hmac.compare_digest(expected, secret_header):
        return

    # 3. Query param fallback (?token=...) for Jira Cloud Webhook URLs
    if token_param and hmac.compare_digest(expected, token_param.strip()):
        return

    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid Jira webhook signature or token.",
    )


@router.post("/jira")
async def jira_webhook(
    request: Request,
    token: str | None = Query(default=None),
) -> dict[str, Any]:
    """Receives Jira issue_updated events and atomically syncs status, priority, and assignee into SQLite."""
    raw_body = await request.body()
    _verify_webhook_secret(raw_body, request, token)

    try:
        payload = await request.json()
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Invalid JSON payload: {exc}") from exc

    event_name = str(payload.get("webhookEvent") or "").strip()
    if event_name not in {"jira:issue_updated", "jira:issue_created"}:
        return {"ok": True, "ignored": True, "reason": f"unsupported_event:{event_name}"}

    issue = payload.get("issue") or {}
    issue_key = str(issue.get("key") or "").strip().upper()
    fields = issue.get("fields") or {}

    raw_status = (fields.get("status") or {}).get("name")
    raw_priority = (fields.get("priority") or {}).get("name")
    assignee_obj = fields.get("assignee")
    assignee_unassigned = "assignee" in fields and assignee_obj is None
    assignee_account_id = (assignee_obj or {}).get("accountId") if isinstance(assignee_obj, dict) else None
    assignee_email = (assignee_obj or {}).get("emailAddress") if isinstance(assignee_obj, dict) else None

    result = apply_jira_webhook_atomic(
        jira_issue_key=issue_key,
        raw_status=raw_status,
        raw_priority=raw_priority,
        assignee_account_id=assignee_account_id,
        assignee_email=assignee_email,
        assignee_unassigned=assignee_unassigned,
    )

    if result.get("updated"):
        changes = result.get("changes") or {}
        summary = ", ".join(f"{k}={v}" for k, v in changes.items()) or "fields updated"
        logger.info(
            f"Jira webhook synced {result.get('ticket_id')} to SQLite ({summary})",
            extra={
                "node": "jira_webhook",
                "jira_issue_key": issue_key,
                "ticket_id": result.get("ticket_id"),
                "tool_status": "updated",
            },
        )
    elif result.get("reason") != "no_changes":
        logger.info(
            f"Jira webhook ignored for {issue_key}: {result.get('reason')}",
            extra={
                "node": "jira_webhook",
                "jira_issue_key": issue_key,
                "ticket_id": result.get("ticket_id"),
                "tool_status": "ignored",
            },
        )

    return {"ok": True, **result}