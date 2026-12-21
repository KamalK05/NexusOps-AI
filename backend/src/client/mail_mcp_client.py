"""MCP client wrapper for sending transactional and user-requested emails via nexusops-mail-mcp sidecar."""

import asyncio
import os
from typing import Any

import warnings
from langchain_core._api.beta_decorator import LangChainBetaWarning

with warnings.catch_warnings():
    warnings.simplefilter("ignore", LangChainBetaWarning)
    from langchain.mcp import MCPAdapter

from langchain.mcp import MCPAdapter

from src.config.config import settings
from src.logging.logger import get_logger

logger = get_logger("it_ops.mail_mcp", settings.log_dir, settings.log_level)

MAIL_MCP_URL = os.getenv("MAIL_MCP_URL", "http://127.0.0.1:8001/mcp")


async def _send_email_async(
    to_email: str,
    subject: str,
    body_text: str,
    body_html: str = "",
    reply_to: str = "",
) -> dict[str, Any]:
    """Calls the `send_email` tool on the nexusops-mail-mcp sidecar over Streamable HTTP."""
    if not to_email:
        return {"sent": False, "reason": "Missing recipient email"}

    try:
        async with MCPAdapter(MAIL_MCP_URL) as adapter:
            tools = await adapter.list_tools()
            send_tool = next((t for t in tools if t.name == "send_email"), None)
            if not send_tool:
                logger.error(
                    "send_email tool not found on MCP server",
                    extra={"url": MAIL_MCP_URL},
                )
                return {"sent": False, "reason": "Tool send_email not found"}

            result = await send_tool.ainvoke(
                {
                    "to_email": to_email,
                    "subject": subject,
                    "body_text": body_text,
                    "body_html": body_html,
                    "reply_to": reply_to,
                }
            )
            logger.info(
                "MCP email call completed",
                extra={"to": to_email, "reply_to": reply_to or None, "subject": subject},
            )
            return result if isinstance(result, dict) else {"sent": True, "raw": str(result)}
    except Exception as exc:
        logger.error(
            "Failed to call mail MCP sidecar",
            extra={"to": to_email, "subject": subject, "error": str(exc)},
        )
        return {"sent": False, "error": str(exc)}


def send_email_sync(
    to_email: str,
    subject: str,
    body_text: str,
    body_html: str = "",
    reply_to: str = "",
) -> dict[str, Any]:
    """Synchronous helper safe to call from LangChain tools, FastAPI, or batch scripts."""
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        loop = None

    if loop and loop.is_running():
        loop.create_task(_send_email_async(to_email, subject, body_text, body_html, reply_to))
        return {"sent": "scheduled"}

    return asyncio.run(_send_email_async(to_email, subject, body_text, body_html, reply_to))


def notify_ticket_created(
    creator_email: str,
    creator_name: str,
    ticket: dict[str, Any],
) -> None:
    """Sends a ticket creation confirmation email to the requester."""
    if not creator_email:
        return
    tid = ticket.get("jira_issue_key") or ticket["ticket_id"]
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
    send_email_sync(to_email=creator_email, subject=subject, body_text=text)


def notify_ticket_assigned(
    creator_email: str,
    creator_name: str,
    assignee_email: str,
    assignee_name: str,
    ticket: dict[str, Any],
) -> None:
    """Sends assignment emails to both the assignee and the ticket creator."""
    tid = ticket.get("jira_issue_key") or ticket["ticket_id"]
    jira_url = ticket.get("jira_url", "")

    if assignee_email:
        send_email_sync(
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
        send_email_sync(
            to_email=creator_email,
            subject=f"[NexusOps] Update on {tid}: Assigned & In Progress",
            body_text=(
                f"Hi {creator_name},\n\n"
                f"Your ticket {tid} has been assigned to {assignee_name} and marked In Progress.\n\n"
                f"Jira Link: {jira_url}\n\n"
                f"— NexusOps Assistant"
            ),
        )