"""FastMCP SMTP sidecar server for NexusOps email notifications and agent-requested emails."""

import os
import smtplib
import socket
from email.message import EmailMessage
from email.utils import formataddr
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from mcp.server.mcpserver import MCPServer

# Load .env from backend/ if present, otherwise from project root
_backend_env = Path(__file__).resolve().parent / ".env"
_root_env = Path(__file__).resolve().parent.parent / ".env"
load_dotenv(dotenv_path=_backend_env if _backend_env.exists() else _root_env)

HOST = os.getenv("FASTMCP_HOST", "127.0.0.1")
PORT = int(os.getenv("FASTMCP_PORT", "8001"))

MAIL_ENABLED = os.getenv("MAIL_ENABLED", "true").lower() in ("1", "true", "yes")
SMTP_HOST = os.getenv("SMTP_HOST", "smtp.gmail.com")
SMTP_PORT = int(os.getenv("SMTP_PORT", "587"))
SMTP_TIMEOUT = float(os.getenv("SMTP_TIMEOUT_SECONDS", "10"))
SMTP_USER = os.getenv("SMTP_USERNAME", "")
SMTP_PASS = os.getenv("SMTP_PASSWORD", "")
FROM_NAME = os.getenv("SMTP_FROM_NAME", "NexusOps AI (No-Reply)")
FROM_EMAIL = os.getenv("SMTP_FROM_EMAIL") or SMTP_USER or "no-reply@nexusops.local"

mcp = MCPServer("nexusops-mail-mcp")


def _failure(reason: str, *, retryable: bool = False, skipped: bool = False) -> dict[str, Any]:
    return {
        "sent": False,
        "skipped": skipped,
        "retryable": retryable,
        "reason": reason,
        "error": reason,
    }


@mcp.tool()
def send_email(
    to_email: str,
    subject: str,
    body_text: str,
    body_html: str = "",
    reply_to: str = "",
    on_behalf_of: str = "",
) -> dict[str, Any]:
    """Send a plain text or HTML email via SMTP using the NexusOps AI system identity."""
    if not MAIL_ENABLED:
        return _failure("MAIL_ENABLED is false", retryable=False, skipped=True)

    if not SMTP_USER or not SMTP_PASS:
        return _failure("SMTP credentials not configured", retryable=False)

    if not to_email or "@" not in to_email:
        return _failure("Missing or invalid recipient email", retryable=False)

    final_text = body_text
    if on_behalf_of:
        attribution = f"\n\n---\nSent via NexusOps AI on behalf of {on_behalf_of}."
        if reply_to:
            attribution += f" Replying to this email goes directly to {reply_to}."
        final_text = f"{body_text}{attribution}"

    msg = EmailMessage()
    msg["From"] = formataddr((FROM_NAME, FROM_EMAIL))
    msg["To"] = to_email
    msg["Subject"] = subject
    if reply_to:
        msg["Reply-To"] = reply_to

    msg.set_content(final_text)
    if body_html:
        msg.add_alternative(body_html, subtype="html")

    last_exc: Exception | None = None
    for attempt in range(2):
        try:
            with smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=SMTP_TIMEOUT) as server:
                server.ehlo()
                server.starttls()
                server.ehlo()
                server.login(SMTP_USER, SMTP_PASS)
                server.send_message(msg)
            return {
                "sent": True,
                "skipped": False,
                "retryable": False,
                "from": formataddr((FROM_NAME, FROM_EMAIL)),
                "to": to_email,
                "reply_to": reply_to or None,
                "subject": subject,
            }
        except smtplib.SMTPAuthenticationError as exc:
            return _failure(f"SMTP authentication failed: {exc}", retryable=False)
        except (smtplib.SMTPException, TimeoutError, OSError, socket.timeout) as exc:
            last_exc = exc
            if attempt == 0:
                continue
            return _failure(f"SMTP send failed: {exc}", retryable=True)
        except Exception as exc:
            return _failure(f"Unexpected SMTP error: {exc}", retryable=False)

    return _failure(f"SMTP send failed: {last_exc}", retryable=True)


if __name__ == "__main__":
    mcp.run(transport="streamable-http", host=HOST, port=PORT)