from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from src.batch.sla_monitor import run_sla_check
from src.database.db import create_ticket_record, get_connection, init_db


def test_sla_warning_breach_and_no_duplicate_alerts(tmp_path: Path) -> None:
    db_path = tmp_path / "test_sla.db"
    init_db(db_path=db_path)

    tk_warn = create_ticket_record(
        employee_id="EMP0001",
        support_team="IT",
        category="VPN & Network",
        priority="High",
        subject="[SLA TEST] Approaching Warning",
        description="At ~80% SLA elapsed.",
        db_path=db_path,
    )
    tk_breach = create_ticket_record(
        employee_id="EMP0001",
        support_team="IT",
        category="Hardware",
        priority="High",
        subject="[SLA TEST] Breached SLA",
        description="Past 100% SLA elapsed.",
        db_path=db_path,
    )

    now = datetime.now(timezone.utc)
    with get_connection(db_path=db_path) as conn:
        # Warning ticket: 80% elapsed
        conn.execute(
            "UPDATE tickets SET created_at = ?, sla_due_at = ? WHERE ticket_id = ?",
            (
                (now - timedelta(hours=3, minutes=12)).isoformat(),
                (now + timedelta(minutes=48)).isoformat(),
                tk_warn["ticket_id"],
            ),
        )
        # Breach ticket: 125% elapsed
        conn.execute(
            "UPDATE tickets SET created_at = ?, sla_due_at = ? WHERE ticket_id = ?",
            (
                (now - timedelta(hours=5)).isoformat(),
                (now - timedelta(hours=1)).isoformat(),
                tk_breach["ticket_id"],
            ),
        )

    with patch("src.batch.sla_monitor.send_email_sync", return_value={"sent": True}) as mock_mail:
        first_run = run_sla_check(db_path=db_path)
        second_run = run_sla_check(db_path=db_path)

    assert tk_warn["ticket_id"] in first_run["warned"]
    assert tk_breach["ticket_id"] in first_run["breached"]
    assert first_run["checked_count"] == 2

    # Second sweep must NOT re-alert
    assert second_run["warned"] == []
    assert second_run["breached"] == []
    assert mock_mail.call_count >= 2