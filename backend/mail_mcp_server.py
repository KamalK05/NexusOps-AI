"""FastMCP mail sidecar server for NexusOps (Resend HTTPS API on Railway, SMTP fallback locally)."""

import json
import os
import smtplib
import socket
import urllib.error
import urllib.request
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
RESEND_API_KEY = os.getenv("RESEND_API_KEY", "").strip()
SMTP_HOST = os.getenv("SMTP_HOST", "smtp.gmail.com")
SMTP_PORT = int(os.getenv("SMTP_PORT", "587"))
SMTP_TIMEOUT = float(os.getenv("SMTP_TIMEOUT_SECONDS", "10"))
SMTP_USER = os.getenv("SMTP_USERNAME", "")
SMTP_PASS = os.getenv("SMTP_PASSWORD", "")
FROM_NAME = os.getenv("SMTP_FROM_NAME", "NexusOps AI (No-Reply)")
FROM_EMAIL = os.getenv("SMTP_FROM_EMAIL") or SMTP_USER or "onboarding@resend.dev"

mcp = MCPServer("nexusops-mail-mcp")


def _failure(reason: str, *, retryable: bool = False, skipped: bool = False) -> dict[str, Any]:
    return {
        "sent": False,
        "skipped": skipped,
        "retryable": retryable,
        "reason": reason,
        "error": reason,
    }


def _send_via_resend(
    *,
    to_email: str,
    subject: str,
    final_text: str,
    body_html: str,
    reply_to: str,
) -> dict[str, Any]:
    sender = formataddr((FROM_NAME, FROM_EMAIL))
    payload: dict[str, Any] = {
        "from": sender,
        "to": [to_email],
        "subject": subject,
        "text": final_text,
    }
    if body_html:
        payload["html"] = body_html
    if reply_to:
        payload["reply_to"] = reply_to

    req = urllib.request.Request(
        "https://api.resend.com/emails",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {RESEND_API_KEY}",
            "Content-Type": "application/json",
            "User-Agent": "nexusops-mail-mcp/1.0",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=SMTP_TIMEOUT) as resp:
            resp_data = json.loads(resp.read().decode("utf-8") or "{}")
            return {
                "sent": True,
                "skipped": False,
                "retryable": False,
                "provider": "resend",
                "id": resp_data.get("id"),
                "from": sender,
                "to": to_email,
                "reply_to": reply_to or None,
                "subject": subject,
            }
    except urllib.error.HTTPError as exc:
        err_body = exc.read().decode("utf-8", errors="ignore")
        retryable = exc.code >= 500 or exc.code == 429
        return _failure(f"Resend API error ({exc.code}): {err_body}", retryable=retryable)
    except Exception as exc:
        return _failure(f"Resend request failed: {exc}", retryable=True)


@mcp.tool()
def send_email(
    to_email: str,
    subject: str,
    body_text: str,
    body_html: str = "",
    reply_to: str = "",
    on_behalf_of: str = "",
) -> dict[str, Any]:
    """Send a plain text or HTML email via Resend HTTPS API (if configured) or SMTP."""
    if not MAIL_ENABLED:
        return _failure("MAIL_ENABLED is false", retryable=False, skipped=True)

    if not to_email or "@" not in to_email:
        return _failure("Missing or invalid recipient email", retryable=False)

    final_text = body_text
    if on_behalf_of:
        attribution = f"\n\n---\nSent via NexusOps AI on behalf of {on_behalf_of}."
        if reply_to:
            attribution += f" Replying to this email goes directly to {reply_to}."
        final_text = f"{body_text}{attribution}"

    # 1. Prefer HTTPS API (Resend) when RESEND_API_KEY is set — bypasses Railway SMTP port blocks
    if RESEND_API_KEY:
        return _send_via_resend(
            to_email=to_email,
            subject=subject,
            final_text=final_text,
            body_html=body_html,
            reply_to=reply_to,
        )

    # 2. Fallback to SMTP (local Docker Compose / environments allowing outbound SMTP)
    if not SMTP_USER or not SMTP_PASS:
        return _failure("Neither RESEND_API_KEY nor SMTP credentials are configured", retryable=False)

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
                "provider": "smtp",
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