"""Unit tests for send_employee_email_tool (src/tools/email_tools.py)."""

import json
from pathlib import Path
import pytest

from src.database.db import init_db
from src.tools.email_tools import send_employee_email_tool


@pytest.fixture
def isolated_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
	import src.database.db as db_mod
	db_file = tmp_path / "email_test.db"
	init_db(db_file)
	orig_get_employee = db_mod.get_employee
	monkeypatch.setattr(
		"src.tools.email_tools.get_employee",
		lambda emp_id: orig_get_employee(emp_id, db_path=db_file),
	)
	return db_file


def test_send_employee_email_rejects_invalid_ids(isolated_db: Path):
    res = json.loads(
        send_employee_email_tool.invoke({
            "sender_employee_id": "EMP9999",
            "recipient_employee_id": "EMP0002",
            "subject": "Hello",
            "body": "Test message",
        })
    )
    assert res["sent"] is False
    assert res["reason"] == "invalid_sender"


def test_send_employee_email_passes_reply_to_and_footer(isolated_db: Path, monkeypatch: pytest.MonkeyPatch):
    captured: dict = {}

    def _fake_send_email_sync(**kwargs):
        captured.update(kwargs)
        return {"sent": True, "to": kwargs["to_email"], "reply_to": kwargs["reply_to"]}

    monkeypatch.setattr("src.tools.email_tools.send_email_sync", _fake_send_email_sync)

    res = json.loads(
        send_employee_email_tool.invoke({
            "sender_employee_id": "EMP0001",
            "recipient_employee_id": "EMP0002",
            "subject": "VPN Check",
            "body": "Please check my VPN access.",
        })
    )
    assert res["sent"] is True
    assert captured["reply_to"] == res["from_employee"]["email"]
    assert captured["to_email"] == res["to_employee"]["email"]
    assert "EMP0001" in captured["on_behalf_of"]