from pathlib import Path

from src.database.db import (
    create_approval_request,
    create_ticket_record,
    get_ops_analytics,
    init_db,
    mark_sla_notified,
)


def test_get_ops_analytics_aggregates_correctly(tmp_path: Path) -> None:
    db_path = tmp_path / "test_analytics.db"
    init_db(db_path=db_path)

    tk1 = create_ticket_record("EMP0001", "IT", "VPN", "High", "VPN down", "Cannot connect", db_path=db_path)
    create_ticket_record("EMP0001", "HR", "Leave", "Medium", "Leave query", "Need balance", db_path=db_path)
    mark_sla_notified(tk1["ticket_id"], level="breach", db_path=db_path)

    create_approval_request("EMP0001", "ADMIN001", "HARDWARE_UPGRADE", "Laptop", "Upgrade", db_path=db_path)

    summary = get_ops_analytics(db_path=db_path)
    assert summary["tickets"]["total"] == 2
    assert summary["tickets"]["by_team"]["IT"] == 1
    assert summary["tickets"]["by_team"]["HR"] == 1
    assert summary["sla"]["breached"] == 1
    assert summary["sla"]["compliance_pct"] == 50.0
    assert summary["approvals"]["by_status"]["PENDING"] == 1