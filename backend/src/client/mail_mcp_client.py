"""MCP client wrapper for sending transactional and user-requested emails via nexusops-mail-mcp sidecar."""

import asyncio
from concurrent.futures import ThreadPoolExecutor
import json
import os
import warnings
from typing import Any

from langchain_core._api.beta_decorator import LangChainBetaWarning

with warnings.catch_warnings():
    warnings.simplefilter("ignore", LangChainBetaWarning)
    from langchain.mcp import MCPAdapter

from src.config.config import settings
from src.logging.logger import get_logger

logger = get_logger("it_ops.mail_mcp", settings.log_dir, settings.log_level)

MAIL_MCP_URL = os.getenv("MAIL_MCP_URL", "http://127.0.0.1:8001/mcp")
MCP_TIMEOUT_SECONDS = float(os.getenv("MAIL_MCP_TIMEOUT_SECONDS", "15"))


def _error_payload(reason: str, *, retryable: bool = True, skipped: bool = False) -> dict[str, Any]:
    return {
        "sent": False,
        "skipped": skipped,
        "retryable": retryable,
        "reason": reason,
        "error": reason,
    }


def _normalize_mcp_result(result: Any) -> dict[str, Any]:
    """Normalizes dict, JSON string, or MCP content-block list responses into a consistent dict."""
    if isinstance(result, dict):
        return dict(result)

    if isinstance(result, str):
        stripped = result.strip()
        if stripped:
            try:
                parsed = json.loads(stripped)
                if isinstance(parsed, dict):
                    return parsed
            except (json.JSONDecodeError, TypeError):
                pass
            low = stripped.lower()
            if "sent" in low and "false" not in low and "error" not in low and "failed" not in low:
                return {"sent": True, "skipped": False, "retryable": False, "raw": stripped}
        return _error_payload(stripped or "Empty MCP response", retryable=True)

    if isinstance(result, list):
        texts: list[str] = []
        for item in result:
            if isinstance(item, dict) and isinstance(item.get("text"), str):
                texts.append(item["text"])
            elif hasattr(item, "text") and isinstance(item.text, str):
                texts.append(item.text)
        joined = "\n".join(texts).strip()
        if joined:
            return _normalize_mcp_result(joined)

    return _error_payload(f"Unexpected MCP response: {type(result).__name__}", retryable=True)


async def send_email_async(
    to_email: str,
    subject: str,
    body_text: str,
    body_html: str = "",
    reply_to: str = "",
    on_behalf_of: str = "",
) -> dict[str, Any]:
    """Calls the `send_email` tool on the nexusops-mail-mcp sidecar over Streamable HTTP."""
    if not to_email or "@" not in to_email:
        return _error_payload("Missing or invalid recipient email", retryable=False)

    payload = {
        "to_email": to_email,
        "subject": subject,
        "body_text": body_text,
        "body_html": body_html,
        "reply_to": reply_to,
        "on_behalf_of": on_behalf_of,
    }

    try:
        async with asyncio.timeout(MCP_TIMEOUT_SECONDS):
            async with MCPAdapter(MAIL_MCP_URL) as adapter:
                tools = await adapter.list_tools()
                send_tool = next((t for t in tools if t.name == "send_email"), None)
                if not send_tool:
                    logger.error(
                        "send_email tool not found on MCP server",
                        extra={"url": MAIL_MCP_URL},
                    )
                    return _error_payload("Tool send_email not found", retryable=False)

                raw_result = await send_tool.ainvoke(payload)

        result = _normalize_mcp_result(raw_result)
        result.setdefault("sent", False)
        result.setdefault("skipped", False)
        result.setdefault("retryable", not result.get("sent", False) and not result.get("skipped", False))
        if not result.get("sent") and not result.get("skipped"):
            reason = result.get("reason") or result.get("error") or "Mail MCP send failed"
            result.setdefault("reason", reason)
            result.setdefault("error", reason)

        logger.info(
            "MCP email call completed",
            extra={
                "to": to_email,
                "reply_to": reply_to or None,
                "subject": subject,
                "sent": bool(result.get("sent")),
                "skipped": bool(result.get("skipped")),
            },
        )
        return result
    except TimeoutError:
        logger.warning(
            "Mail MCP sidecar timed out",
            extra={"to": to_email, "subject": subject, "url": MAIL_MCP_URL},
        )
        return _error_payload("Mail MCP request timed out", retryable=True)
    except Exception as exc:
        logger.error(
            "Failed to call mail MCP sidecar",
            extra={"to": to_email, "subject": subject, "error": str(exc)},
        )
        return _error_payload(f"Mail MCP unavailable: {exc}", retryable=True)


def _run_coro_in_worker_loop(coro: Any) -> dict[str, Any]:
    def _runner() -> dict[str, Any]:
        return asyncio.run(coro)

    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(_runner)
        try:
            return future.result(timeout=MCP_TIMEOUT_SECONDS + 5)
        except Exception as exc:
            logger.error("Worker thread failed executing mail MCP call", extra={"error": str(exc)})
            return _error_payload(f"Mail execution failed: {exc}", retryable=True)


def send_email_sync(
    to_email: str,
    subject: str,
    body_text: str,
    body_html: str = "",
    reply_to: str = "",
    on_behalf_of: str = "",
) -> dict[str, Any]:
    """Synchronous helper safe to call from LangChain tools, FastAPI, or batch scripts."""
    coro = send_email_async(
        to_email=to_email,
        subject=subject,
        body_text=body_text,
        body_html=body_html,
        reply_to=reply_to,
        on_behalf_of=on_behalf_of,
    )

    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        loop = None

    if loop and loop.is_running():
        return _run_coro_in_worker_loop(coro)

    try:
        return asyncio.run(coro)
    except Exception as exc:
        logger.error("Failed running mail MCP coroutine", extra={"error": str(exc)})
        return _error_payload(f"Mail execution failed: {exc}", retryable=True)


def notify_ticket_created(
    creator_email: str,
    creator_name: str,
    ticket: dict[str, Any],
) -> dict[str, Any] | None:
    """Sends a ticket creation confirmation email to the requester."""
    if not creator_email:
        return None
    tid = ticket.get("jira_issue_key") or ticket.get("ticket_id", "")
    subject = f"[NexusOps] Ticket Created: {tid} - {ticket.get('subject', '')}"
    text = (
        f"Hi {creator_name},\n\n"
        f"Your support ticket has been created and queued for assignment.\n\n"
        f"Ticket ID: {tid}\n"
        f"Team: {ticket.get('support_team')}\n"
        f"Priority: {ticket.get('priority')}\n"
        f"Status: {ticket.get('status', 'Open')}\n"
        f"Jira Link: {ticket.get('jira_url', '')}\n\n"
        f"You will receive another email once it is assigned and moved to In Progress.\n\n"
        f"— NexusOps Assistant"
    )
    return send_email_sync(to_email=creator_email, subject=subject, body_text=text)


def notify_ticket_assigned(
    creator_email: str,
    creator_name: str,
    assignee_email: str,
    assignee_name: str,
    ticket: dict[str, Any],
) -> dict[str, Any]:
    """Sends assignment emails to both the assignee and the ticket creator."""
    tid = ticket.get("jira_issue_key") or ticket.get("ticket_id", "")
    jira_url = ticket.get("jira_url", "")
    results: dict[str, Any] = {}

    if assignee_email:
        results["assignee"] = send_email_sync(
            to_email=assignee_email,
            subject=f"[NexusOps] Assigned to You: {tid} - {ticket.get('subject', '')}",
            body_text=(
                f"Hi {assignee_name},\n\n"
                f"Ticket {tid} has been assigned to you and marked In Progress.\n\n"
                f"Priority: {ticket.get('priority')}\n"
                f"Reported By: {creator_name}\n"
                f"Jira Link: {jira_url}\n\n"
                f"— NexusOps Assistant"
            ),
        )

    if creator_email:
        results["creator"] = send_email_sync(
            to_email=creator_email,
            subject=f"[NexusOps] Update on {tid}: Assigned & In Progress",
            body_text=(
                f"Hi {creator_name},\n\n"
                f"Your ticket {tid} has been assigned to {assignee_name} and marked In Progress.\n\n"
                f"Jira Link: {jira_url}\n\n"
                f"— NexusOps Assistant"
            ),
        )

    return results