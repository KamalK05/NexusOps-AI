from pathlib import Path
from unittest.mock import patch

import pytest

from src.database.db import init_db
from src.workflows.approval_service import resolve_approval, submit_approval


def test_approval_chain_approve_creates_ticket_and_enforces_auth(tmp_path: Path) -> None:
    db_path = tmp_path / "test_approvals.db"
    init_db(db_path=db_path)

    with patch("src.workflows.approval_service.send_email_sync", return_value={"sent": True}) as mock_mail:
        req = submit_approval(
            requester_id="EMP0001",
            approver_id="ADMIN001",
            request_type="HARDWARE_UPGRADE",
            title="MacBook Pro M4 upgrade",
            justification="Current laptop stalls during local Docker builds",
            payload={"support_team": "IT", "category": "Hardware", "priority": "High"},
            db_path=db_path,
        )
        assert req["status"] == "PENDING"
        assert mock_mail.call_count == 1

        # Unauthorized approver must be blocked
        with pytest.raises(ValueError, match="not authorized"):
            resolve_approval(req["approval_id"], approver_id="EMP0002", decision="APPROVED", db_path=db_path)

        # Authorized approver succeeds & auto-creates CORPIT-* ticket
        result = resolve_approval(
            req["approval_id"],
            approver_id="ADMIN001",
            decision="APPROVED",
            comment="Approved for Q1 budget",
            db_path=db_path,
        )
        assert result["approval"]["status"] == "APPROVED"
        assert result["created_ticket"] is not None
        assert result["created_ticket"]["ticket_id"].startswith("CORPIT-")
        assert mock_mail.call_count == 2