from pathlib import Path
from unittest.mock import patch

import pytest

from src.database.db import init_db
from src.workflows.lifecycle_service import run_lifecycle_workflow


def test_onboarding_and_offboarding_fan_out_tickets(tmp_path: Path) -> None:
    db_path = tmp_path / "test_lifecycle.db"
    init_db(db_path=db_path)

    with patch("src.workflows.lifecycle_service.send_email_sync", return_value={"sent": True}) as mock_mail:
        onboard = run_lifecycle_workflow(
            action="ONBOARDING",
            employee_id="EMP0001",
            effective_date="2027-01-05",
            triggered_by="EMP0002",
            db_path=db_path,
        )
        assert onboard["ticket_count"] == 4
        assert sum(1 for t in onboard["tickets_created"] if t.startswith("CORPIT-")) == 2
        assert sum(1 for t in onboard["tickets_created"] if t.startswith("CORPHR-")) == 2
        assert onboard["email_sent"] is True

        offboard = run_lifecycle_workflow(
            action="OFFBOARDING",
            employee_id="EMP0001",
            effective_date="2027-06-30",
            triggered_by="ADMIN001",
            db_path=db_path,
        )
        assert offboard["ticket_count"] == 4
        assert mock_mail.call_count == 2

    with pytest.raises(ValueError, match="ONBOARDING"):
        run_lifecycle_workflow("INVALID", "EMP0001", "2027-01-01", "ADMIN001", db_path=db_path)