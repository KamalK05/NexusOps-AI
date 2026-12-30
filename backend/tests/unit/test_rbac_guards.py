"""Unit tests for RBAC guards in chat nodes and FastAPI endpoints."""

from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage, HumanMessage

from api.main import app
from src.agents.nodes import agent_decision_node
from src.security.auth import get_current_user


@pytest.fixture(autouse=True)
def _offline_llm_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "test-dummy-key")
    monkeypatch.setattr("src.model.llm_factory.get_resilient_llm", lambda *args, **kwargs: MagicMock())


def _mock_user(emp_id: str, dept: str, role: str, is_admin: int = 0) -> dict:
    return {
        "employee_id": emp_id,
        "full_name": f"Test {emp_id}",
        "department": dept,
        "role_title": role,
        "is_admin": is_admin,
        "is_support_agent": 0,
    }


def _base_state(emp_profile: dict, text: str) -> dict:
    return {
        "employee_id": emp_profile["employee_id"],
        "employee_profile": emp_profile,
        "messages": [HumanMessage(content=text)],
        "flow_steps": [],
        "token_usage_log": [],
        "tool_events": [],
    }


def test_chat_blocks_lifecycle_for_non_hr() -> None:
    emp = _mock_user("EMP0001", "Engineering", "Software Engineer", is_admin=0)
    fake_llm = MagicMock()
    fake_llm.bind_tools.return_value = fake_llm
    fake_llm.invoke.return_value = AIMessage(
        content="",
        tool_calls=[
            {
                "name": "trigger_lifecycle_workflow",
                "args": {
                    "action": "ONBOARDING",
                    "employee_id": "EMP0003",
                    "effective_date": "2027-02-01",
                },
                "id": "call_1",
            }
        ],
    )

    with (
        patch("src.agents.nodes.get_resilient_llm", return_value=fake_llm),
        patch("src.model.llm_factory.get_resilient_llm", return_value=fake_llm),
    ):
        res = agent_decision_node(
            _base_state(emp, "Start onboarding for EMP0003 effective 2027-02-01"),
            {"configurable": {"thread_id": "t1"}},
        )

    assert res["last_intent"] == "rbac_denied"
    assert "Access denied" in res["messages"][0].content


def test_chat_blocks_decide_approval_for_non_manager() -> None:
    emp = _mock_user("EMP0001", "Engineering", "Software Engineer", is_admin=0)
    fake_llm = MagicMock()
    fake_llm.bind_tools.return_value = fake_llm
    fake_llm.invoke.return_value = AIMessage(
        content="",
        tool_calls=[
            {
                "name": "decide_approval",
                "args": {
                    "approval_id": "APR-1",
                    "approver_id": "ADMIN001",
                    "decision": "APPROVED",
                },
                "id": "call_2",
            }
        ],
    )

    with (
        patch("src.agents.nodes.get_resilient_llm", return_value=fake_llm),
        patch("src.model.llm_factory.get_resilient_llm", return_value=fake_llm),
    ):
        res = agent_decision_node(
            _base_state(emp, "Approve APR-1"),
            {"configurable": {"thread_id": "t2"}},
        )

    assert res["last_intent"] == "rbac_denied"
    assert "Managers" in res["messages"][0].content


def test_chat_overwrites_spoofed_approver_id_for_manager() -> None:
    mgr = _mock_user("EMP0010", "IT", "IT Manager", is_admin=0)
    fake_llm = MagicMock()
    fake_llm.bind_tools.return_value = fake_llm
    fake_llm.invoke.return_value = AIMessage(
        content="",
        tool_calls=[
            {
                "name": "decide_approval",
                "args": {
                    "approval_id": "APR-1",
                    "approver_id": "SPOOFED_ID",
                    "decision": "APPROVED",
                },
                "id": "call_3",
            }
        ],
    )

    with (
        patch("src.agents.nodes.get_resilient_llm", return_value=fake_llm),
        patch("src.model.llm_factory.get_resilient_llm", return_value=fake_llm),
    ):
        res = agent_decision_node(
            _base_state(mgr, "Approve APR-1"),
            {"configurable": {"thread_id": "t3"}},
        )

    assert res["last_intent"] == "tool_call"
    assert res["messages"][0].tool_calls[0]["args"]["approver_id"] == "EMP0010"


def test_api_blocks_non_manager_from_logs_analytics_and_decide() -> None:
    app.dependency_overrides[get_current_user] = lambda: _mock_user(
        "EMP0001", "Engineering", "Software Engineer", is_admin=0
    )
    client = TestClient(app)
    try:
        assert client.get("/api/v1/logs").status_code == 403
        assert client.get("/api/v1/analytics/summary").status_code == 403
        assert (
            client.post("/api/v1/approvals/APR-1/decide", json={"decision": "APPROVED"}).status_code
            == 403
        )
    finally:
        app.dependency_overrides.clear()


def test_chat_overwrites_spoofed_employee_id_for_self_service() -> None:
    emp = _mock_user("EMP0001", "Engineering", "Software Engineer", is_admin=0)
    fake_llm = MagicMock()
    fake_llm.bind_tools.return_value = fake_llm
    fake_llm.invoke.return_value = AIMessage(
        content="",
        tool_calls=[
            {
                "name": "submit_leave_request",
                "args": {
                    "employee_id": "EMP9999",
                    "leave_type": "Casual Leave",
                    "start_date": "2027-01-26",
                    "end_date": "2027-01-27",
                    "reason": "Family event",
                },
                "id": "call_self_1",
            }
        ],
    )
    route_self_service = MagicMock(intent="self_service", confidence=0.95)

    with (
        patch("src.agents.nodes.classify_intent", return_value=route_self_service),
        patch("src.agents.nodes.get_resilient_llm", return_value=fake_llm),
        patch("src.model.llm_factory.get_resilient_llm", return_value=fake_llm),
    ):
        res = agent_decision_node(
            _base_state(emp, "Apply leave from 2027-01-26 to 2027-01-27"),
            {"configurable": {"thread_id": "t4"}},
        )

    assert res["last_intent"] == "tool_call"
    assert res["messages"][0].tool_calls[0]["args"]["employee_id"] == "EMP0001"


def test_followup_leave_details_bypasses_kb_search() -> None:
    emp = _mock_user("EMP0001", "Engineering", "Software Engineer", is_admin=0)
    fake_llm = MagicMock()
    fake_llm.bind_tools.return_value = fake_llm
    fake_llm.invoke.return_value = AIMessage(
        content="",
        tool_calls=[
            {
                "name": "submit_leave_request",
                "args": {
                    "employee_id": "EMP0001",
                    "leave_type": "Casual Leave",
                    "start_date": "2027-01-26",
                    "end_date": "2027-01-27",
                    "reason": "Family event",
                },
                "id": "call_self_2",
            }
        ],
    )
    route_self_service = MagicMock(intent="self_service", confidence=0.95)

    state = _base_state(emp, "Casual Leave, 2027-01-26, 2027-01-27, Family Event.")
    state["messages"] = [
        HumanMessage(content="I want to apply for leave."),
        AIMessage(content="Please provide the following details to submit your leave request:\n1. Leave Type"),
        HumanMessage(content="Casual Leave, 2027-01-26, 2027-01-27, Family Event."),
    ]

    with (
        patch("src.agents.nodes.classify_intent", return_value=route_self_service),
        patch("src.agents.nodes.get_resilient_llm", return_value=fake_llm),
        patch("src.model.llm_factory.get_resilient_llm", return_value=fake_llm),
        patch("src.agents.nodes.handle_kb_search") as mock_kb,
    ):
        res = agent_decision_node(state, {"configurable": {"thread_id": "t5"}})

    mock_kb.assert_not_called()
    assert res["last_intent"] == "tool_call"