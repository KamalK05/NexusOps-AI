"""Unit & integration tests for leave balance, overlap checks, pending days, and atomic deduction."""

from pathlib import Path
from unittest.mock import patch

import pytest

from src.database.db import (
    count_business_days,
    find_overlapping_leave_request,
    get_leave_balances,
    get_pending_leave_days,
    init_db,
)
from src.tools.self_service_tools import submit_leave_request_tool
from src.workflows.approval_service import resolve_approval


@pytest.fixture
def isolated_leave_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    import src.database.db as db_mod
    import src.workflows.approval_service as approval_mod

    db_file = tmp_path / "test_leave.db"
    init_db(db_file)

    monkeypatch.setattr("src.config.config.settings.db_path", db_file)
    monkeypatch.setattr("src.database.leaves.settings.db_path", db_file)

    for fn_name in (
        "find_overlapping_leave_request",
        "get_leave_balances",
        "get_pending_leave_days",
        "get_manager_id",
    ):
        orig_fn = getattr(db_mod, fn_name)
        monkeypatch.setattr(
            f"src.tools.self_service_tools.{fn_name}",
            lambda *args, _fn=orig_fn, **kwargs: _fn(*args, **{**kwargs, "db_path": db_file}),
        )

    orig_submit = approval_mod.submit_approval
    monkeypatch.setattr(
        "src.tools.self_service_tools.submit_approval",
        lambda *args, **kwargs: orig_submit(*args, **{**kwargs, "db_path": db_file}),
    )

    return db_file


def test_count_business_days_skips_weekends():
    # 2027-01-10 is Sunday, 2027-01-11 is Monday -> 1 working day
    assert count_business_days("2027-01-10", "2027-01-11") == 1.0
    # 2027-02-04 (Thu) to 2027-02-07 (Sun) -> 2 working days
    assert count_business_days("2027-02-04", "2027-02-07") == 2.0
    # 2027-01-04 (Mon) to 2027-01-06 (Wed) -> 3 working days
    assert count_business_days("2027-01-04", "2027-01-06") == 3.0


def test_overlapping_leave_blocked_for_pending_and_approved(isolated_leave_db: Path):
    with patch("src.workflows.approval_service.send_email_sync", return_value={"sent": True}):
        first = submit_leave_request_tool.invoke({
            "employee_id": "EMP0001",
            "leave_type": "Casual Leave",
            "start_date": "2027-01-09",  # Sat
            "end_date": "2027-01-11",    # Mon -> 1 working day
            "reason": "Family event",
        })
        assert first["submitted"] is True
        assert first["working_days"] == 1.0

        # Exact/partial overlap while PENDING must be blocked
        overlap = find_overlapping_leave_request("EMP0001", "2027-01-10", "2027-01-12", db_path=isolated_leave_db)
        assert overlap is not None
        assert overlap["approval_id"] == first["approval_id"]

        blocked = submit_leave_request_tool.invoke({
            "employee_id": "EMP0001",
            "leave_type": "Casual Leave",
            "start_date": "2027-01-10",
            "end_date": "2027-01-12",
            "reason": "Duplicate overlap",
        })
        assert blocked["submitted"] is False
        assert blocked["conflict"] is True
        assert "PENDING or APPROVED" in blocked["message"]


def test_pending_days_tracked_and_blocks_overcommit(isolated_leave_db: Path):
    with patch("src.workflows.approval_service.send_email_sync", return_value={"sent": True}):
        # Request 1: 3 working days (Mon-Wed)
        r1 = submit_leave_request_tool.invoke({
            "employee_id": "EMP0001",
            "leave_type": "Casual Leave",
            "start_date": "2027-01-04",
            "end_date": "2027-01-06",
            "reason": "Trip 1",
        })
        assert r1["submitted"] is True
        assert r1["already_pending_days_before_this"] == 0.0
        assert r1["projected_remaining_after_all_approvals"] == 9.0

        assert get_pending_leave_days("EMP0001", 2027, "CSL", db_path=isolated_leave_db) == 3.0

        # Request 2: non-overlapping 2 working days (Thu-Fri)
        r2 = submit_leave_request_tool.invoke({
            "employee_id": "EMP0001",
            "leave_type": "Casual Leave",
            "start_date": "2027-01-07",
            "end_date": "2027-01-08",
            "reason": "Trip 2",
        })
        assert r2["submitted"] is True
        assert r2["already_pending_days_before_this"] == 3.0
        assert r2["projected_remaining_after_all_approvals"] == 7.0

        # Request 3: 10 working days (exceeds 7 effective available) -> blocked
        r3 = submit_leave_request_tool.invoke({
            "employee_id": "EMP0001",
            "leave_type": "Casual Leave",
            "start_date": "2027-02-01",
            "end_date": "2027-02-12",
            "reason": "Too many days",
        })
        assert r3["submitted"] is False
        assert r3["insufficient_balance"] is True
        assert r3["effective_available_days"] == 7.0


def test_leave_approval_deducts_atomically_without_ticket(isolated_leave_db: Path):
    with patch("src.workflows.approval_service.send_email_sync", return_value={"sent": True}):
        req = submit_leave_request_tool.invoke({
            "employee_id": "EMP0001",
            "leave_type": "Casual Leave",
            "start_date": "2027-02-04",  # Thu
            "end_date": "2027-02-07",    # Sun -> 2 working days
            "reason": "Family event",
        })
        assert req["submitted"] is True

        res = resolve_approval(
            req["approval_id"],
            approver_id="ITMGR01",
            decision="APPROVED",
            comment="Approved",
            db_path=isolated_leave_db,
        )
        assert res["approval"]["status"] == "APPROVED"
        assert res.get("created_ticket") is None

        balances = get_leave_balances("EMP0001", year=2027, db_path=isolated_leave_db)
        csl = next(b for b in balances if b["leave_type"] == "CSL")
        assert csl["used_days"] == 2.0
        assert csl["remaining_days"] == 10.0