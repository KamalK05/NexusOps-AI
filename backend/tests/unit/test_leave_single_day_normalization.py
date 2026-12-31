"""Regression tests for single-day leave normalization and leave-year balance deduction."""

import json
from src.tools import self_service_tools
from src.workflows import approval_service


def test_submit_leave_request_defaults_end_date_to_start_date(monkeypatch):
    captured: dict = {}

    monkeypatch.setattr(
        self_service_tools,
        "find_overlapping_leave_request",
        lambda **kwargs: None,
    )
    monkeypatch.setattr(
        self_service_tools,
        "count_business_days",
        lambda start, end: 1.0 if start == end == "2027-01-11" else 0.0,
    )
    monkeypatch.setattr(
        self_service_tools,
        "normalize_leave_type",
        lambda leave_type: "CSL",
    )
    monkeypatch.setattr(
        self_service_tools,
        "get_leave_balances",
        lambda employee_id, year=None: [
            {"leave_type": "CSL", "year": year, "remaining_days": 12.0}
        ],
    )
    monkeypatch.setattr(
        self_service_tools,
        "get_pending_leave_days",
        lambda employee_id, year, leave_type: 0.0,
    )
    monkeypatch.setattr(
        self_service_tools,
        "get_manager_id",
        lambda employee_id: "MGR001",
    )

    def _fake_submit_approval(**kwargs):
        captured.update(kwargs)
        return {"approval_id": "APR-99", "status": "PENDING"}

    monkeypatch.setattr(self_service_tools, "submit_approval", _fake_submit_approval)

    result = self_service_tools.submit_leave_request_tool.invoke(
        {
            "employee_id": "EMP001",
            "leave_type": "Casual Leave",
            "start_date": "2027-01-11",
            "end_date": None,
            "reason": "Attend family function",
        }
    )

    assert result["submitted"] is True
    assert result["year"] == 2027
    assert result["working_days"] == 1.0
    assert captured["payload"]["start_date"] == "2027-01-11"
    assert captured["payload"]["end_date"] == "2027-01-11"
    assert captured["payload"]["working_days"] == 1.0


def test_resolve_approval_calls_deduct_leave_atomic_for_2027_leave(monkeypatch, tmp_path):
    """Ensures approving a 2027 LEAVE_REQUEST invokes deduct_leave_atomic with the payload dates."""
    deduct_calls: list[dict] = []

    monkeypatch.setattr(
        approval_service,
        "decide_approval_request",
        lambda **kwargs: {
            "approval_id": "APR-1",
            "requester_id": "EMP001",
            "requester_name": "Anas Kamil",
            "requester_email": None,
            "approver_id": "MGR001",
            "approver_name": "Vivek Sen",
            "request_type": "LEAVE_REQUEST",
            "title": "Casual Leave: 2027-01-11 to 2027-01-11 (1 working day(s))",
            "justification": "family event",
            "status": "APPROVED",
            "payload_json": json.dumps(
                {
                    "leave_type": "Casual Leave",
                    "start_date": "2027-01-11",
                    "end_date": "2027-01-11",
                    "working_days": 1,
                }
            ),
        },
    )

    def _fake_deduct_leave_atomic(**kwargs):
        deduct_calls.append(kwargs)
        return {
            "deducted": True,
            "leave_type": "CSL",
            "year": 2027,
            "days": 1,
            "remaining_days": 11,
        }

    monkeypatch.setattr(approval_service, "deduct_leave_atomic", _fake_deduct_leave_atomic)
    monkeypatch.setattr(approval_service, "notify_users", lambda **kwargs: None)

    res = approval_service.resolve_approval(
        approval_id="APR-1",
        approver_id="MGR001",
        decision="APPROVED",
        comment="Approved",
        db_path=tmp_path / "test.db",
    )

    assert res["approval"]["status"] == "APPROVED"
    assert len(deduct_calls) == 1
    assert deduct_calls[0]["start_date"] == "2027-01-11"
    assert deduct_calls[0]["end_date"] == "2027-01-11"
    assert deduct_calls[0]["approval_id"] == "APR-1"