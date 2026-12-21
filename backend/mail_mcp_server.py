"""FastMCP SMTP sidecar server for NexusOps email notifications and agent-requested emails."""

import os
import smtplib
from email.message import EmailMessage
from email.utils import formataddr
from pathlib import Path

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
SMTP_USER = os.getenv("SMTP_USERNAME", "")
SMTP_PASS = os.getenv("SMTP_PASSWORD", "")
FROM_NAME = os.getenv("SMTP_FROM_NAME", "NexusOps AI (No-Reply)")
FROM_EMAIL = os.getenv("SMTP_FROM_EMAIL") or SMTP_USER or "no-reply@nexusops.local"

mcp = MCPServer("nexusops-mail-mcp")


@mcp.tool()
def send_email(
    to_email: str,
    subject: str,
    body_text: str,
    body_html: str = "",
    reply_to: str = "",
    on_behalf_of: str = "",
) -> dict:
    """Send a plain text or HTML email via SMTP using the NexusOps AI system identity."""
    if not MAIL_ENABLED:
        return {"sent": False, "skipped": True, "reason": "MAIL_ENABLED is false"}

    if not SMTP_USER or not SMTP_PASS:
        return {"sent": False, "reason": "SMTP credentials not configured"}

    if not to_email:
        return {"sent": False, "reason": "Missing recipient email"}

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

    try:
        with smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=10) as server:
            server.starttls()
            server.login(SMTP_USER, SMTP_PASS)
            server.send_message(msg)
        return {
            "sent": True,
            "from": formataddr((FROM_NAME, FROM_EMAIL)),
            "to": to_email,
            "reply_to": reply_to or None,
            "subject": subject,
        }
    except Exception as exc:
        return {"sent": False, "error": str(exc)}


if __name__ == "__main__":
    mcp.run(transport="streamable-http", host=HOST, port=PORT)