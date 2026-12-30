"""Offline Evaluation Suite for NexusOps Hybrid RAG Retrieval, Routing & Regression Guards.

Run from repo root:
    python evals/run_evals.py
"""

import json
import sys
import tempfile
from pathlib import Path
from unittest.mock import MagicMock, patch

from langchain_core.messages import AIMessage, HumanMessage

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.agents.flows.ticket_creation import handle_direct_ticket_request, handle_pending_escalation
from src.agents.nodes import agent_decision_node
from src.knowledge.kb_ingestion import DeterministicHashEmbeddings, hybrid_kb_search


def run_retrieval_eval(top_k: int = 3) -> dict:
    golden_path = Path(__file__).resolve().parent / "golden_kb_eval.json"
    all_cases = json.loads(golden_path.read_text(encoding="utf-8"))
    cases = [c for c in all_cases if "expected_file" in c]
    docs_dir = ROOT / "data" / "kb_docs"

    hits = 0
    reciprocal_ranks = []

    with tempfile.TemporaryDirectory() as tmp_dir:
        chroma_dir = Path(tmp_dir) / "eval_chroma"
        emb = DeterministicHashEmbeddings()

        print(f"Running Hybrid RAG Retrieval Eval ({len(cases)} cases, top_k={top_k})...\n")
        for idx, case in enumerate(cases, start=1):
            results = hybrid_kb_search(
                query=case["query"],
                top_k=top_k,
                docs_dir=docs_dir,
                chroma_path=chroma_dir,
                embedding_fn=emb,
            )
            retrieved_files = [Path(r.get("local_path", "").split("#")[0]).name for r in results]
            expected = case["expected_file"]

            if expected in retrieved_files:
                rank = retrieved_files.index(expected) + 1
                hits += 1
                reciprocal_ranks.append(1.0 / rank)
                status = f"PASS (rank {rank})"
            else:
                reciprocal_ranks.append(0.0)
                status = f"MISS (got {retrieved_files})"

            print(f"  [{idx:02d}] {status:22s} | {case['query'][:55]}")

    hit_rate = hits / len(cases) if cases else 0.0
    mrr = sum(reciprocal_ranks) / len(cases) if cases else 0.0

    summary = {
        "total_cases": len(cases),
        "hits": hits,
        "hit_rate_at_k": round(hit_rate, 4),
        "mrr": round(mrr, 4),
        "top_k": top_k,
    }
    print("\n--- Retrieval Eval Summary ---")
    print(json.dumps(summary, indent=2))
    return summary


def _make_route(intent: str, confidence: float = 0.95):
    route = MagicMock()
    route.intent = intent
    route.confidence = confidence
    return route


def run_routing_eval() -> dict:
    """Offline eval checking that policy/typo queries use KB and self-service/admin prompts bypass it."""
    cases = [
        {
            "name": "leave_policy_uses_kb",
            "messages": [HumanMessage(content="What is the policy for leave, PTO, and attendance?")],
            "route": _make_route("policy_lookup"),
            "expect_kb": True,
        },
        {
            "name": "typo_vpn_policy_uses_kb",
            "messages": [HumanMessage(content="VPN pilocy")],
            "route": _make_route("policy_lookup"),
            "expect_kb": True,
        },
        {
            "name": "typo_leave_policy_uses_kb",
            "messages": [HumanMessage(content="leav polcy for sick days")],
            "route": _make_route("policy_lookup"),
            "expect_kb": True,
        },
        {
            "name": "apply_leave_bypasses_kb",
            "messages": [HumanMessage(content="Apply for 2 days of Casual Leave from 2027-02-04 to 2027-02-07 for a family event")],
            "route": _make_route("self_service"),
            "expect_kb": False,
        },
        {
            "name": "followup_leave_details_bypasses_kb",
            "messages": [
                HumanMessage(content="I want to apply for leave."),
                AIMessage(content="Please provide the following details to submit your leave request:\n1. Leave Type"),
                HumanMessage(content="Casual Leave, 2027-01-26, 2027-01-27, Family Event."),
            ],
            "route": _make_route("self_service"),
            "expect_kb": False,
        },
        {
            "name": "leave_balance_bypasses_kb",
            "messages": [HumanMessage(content="Check my leave balance for 2027.")],
            "route": _make_route("self_service"),
            "expect_kb": False,
        },
        {
            "name": "expense_claim_bypasses_kb",
            "messages": [HumanMessage(content="I want to submit an expense reimbursement claim.")],
            "route": _make_route("self_service"),
            "expect_kb": False,
        },
        {
            "name": "hr_letter_bypasses_kb",
            "messages": [HumanMessage(content="I need an Employment Verification letter.")],
            "route": _make_route("self_service"),
            "expect_kb": False,
        },
        {
            "name": "lifecycle_onboarding_bypasses_kb",
            "messages": [HumanMessage(content="Start onboarding for EMP002")],
            "route": _make_route("lifecycle_action"),
            "expect_kb": False,
        },
        {
            "name": "approval_action_bypasses_kb",
            "messages": [HumanMessage(content="Approve leave request APR-101")],
            "route": _make_route("approval_action"),
            "expect_kb": False,
        },
    ]

    emp = {
        "employee_id": "EMP0001",
        "full_name": "Kamal Kant",
        "department": "Engineering",
        "role_title": "Senior Software Engineer",
        "is_admin": 0,
        "is_support_agent": 0,
    }
    fake_llm = MagicMock()
    fake_llm.bind_tools.return_value = fake_llm
    fake_llm.invoke.return_value = AIMessage(content="ok")

    passed = 0
    print(f"\nRunning Routing / KB-Bypass Eval ({len(cases)} cases)...\n")
    for idx, case in enumerate(cases, start=1):
        state = {
            "employee_id": emp["employee_id"],
            "employee_profile": emp,
            "messages": case["messages"],
            "flow_steps": [],
            "token_usage_log": [],
            "tool_events": [],
        }
        with (
            patch("src.agents.nodes.classify_intent", return_value=case["route"]),
            patch("src.agents.nodes.get_resilient_llm", return_value=fake_llm),
            patch("src.agents.nodes.handle_kb_search", return_value={"messages": [AIMessage(content="kb")]}) as mock_kb,
        ):
            agent_decision_node(state, {"configurable": {"thread_id": f"eval-{idx}"}})
            called_kb = mock_kb.called

        ok = called_kb == case["expect_kb"]
        if ok:
            passed += 1
        print(f"  [{idx:02d}] {'PASS' if ok else 'FAIL':6s} | {case['name']:36s} | kb_called={called_kb}")

    summary = {"total_cases": len(cases), "passed": passed, "pass_rate": round(passed / len(cases), 4)}
    print("\n--- Routing Eval Summary ---")
    print(json.dumps(summary, indent=2))
    return summary


def run_ticket_and_oob_eval() -> dict:
    """Regression evals for context-pollution and no-double-confirmation ticket creation."""
    passed = 0
    total = 2
    print(f"\nRunning Ticket & Out-of-KB Regression Eval ({total} cases)...\n")

    # 1. Context pollution guard: "VPN pilocy" -> "Help to create a ticket." must ask for details
    res_pollute = handle_direct_ticket_request(
        state={"last_intent": "policy_lookup_answered", "last_created_ticket": None},
        all_messages=[
            HumanMessage(content="VPN pilocy"),
            AIMessage(content="Here is what I found in our local knowledge base..."),
            HumanMessage(content="Help to create a ticket."),
        ],
        latest_text="Help to create a ticket.",
        emp_id="EMP0001",
        is_post_tool_return=False,
        is_email_flow_active=False,
        is_bare_emp_id=False,
        steps=[],
        tool_events=[],
        token_log=[],
    )
    ok_1 = res_pollute is not None and res_pollute.get("last_intent") == "escalation_need_description"
    if ok_1:
        passed += 1
    print(
        f"  [01] {'PASS' if ok_1 else 'FAIL':6s} | {'no_context_pollution_after_policy':36s} "
        f"| last_intent={(res_pollute or {}).get('last_intent')}"
    )

    # 2. No double confirmation: awaiting_description + out-of-KB Slack issue -> auto-create ticket
    fake_ticket_json = json.dumps({
        "created": True,
        "ticket": {
            "ticket_id": "CORPIT-999",
            "subject": "Slack not working",
            "description": "Slack is not working hence getting issue accessing client conversations.",
            "jira_url": "https://example.atlassian.net/browse/CORPIT-999",
        },
    })
    with (
        patch("src.agents.flows.ticket_creation.hybrid_kb_search", return_value=[]),
        patch("src.agents.flows.ticket_creation._filter_relevant_kb_articles", return_value=[]),
        patch("src.agents.flows.ticket_creation.create_ticket_tool") as mock_create,
    ):
        mock_create.invoke.return_value = fake_ticket_json
        res_oob = handle_pending_escalation(
            latest_text="Slack is not working hence getting issue accessing client conversations.",
            emp_id="EMP0001",
            pending_esc={
                "stage": "awaiting_description",
                "initial_query": "Help to create a ticket.",
                "employee_id": "EMP0001",
                "kb_checked": False,
            },
            steps=[],
            tool_events=[],
            token_log=[],
        )
    ok_2 = (
        res_oob is not None
        and res_oob.get("last_intent") == "ticket_auto_created"
        and mock_create.invoke.called
    )
    if ok_2:
        passed += 1
    print(
        f"  [02] {'PASS' if ok_2 else 'FAIL':6s} | {'no_double_confirm_oob_slack_ticket':36s} "
        f"| last_intent={(res_oob or {}).get('last_intent')}"
    )

    summary = {"total_cases": total, "passed": passed, "pass_rate": round(passed / total, 4)}
    print("\n--- Ticket & OOB Regression Summary ---")
    print(json.dumps(summary, indent=2))
    return summary


if __name__ == "__main__":
    run_retrieval_eval(top_k=3)
    routing = run_routing_eval()
    regressions = run_ticket_and_oob_eval()
    if routing["passed"] != routing["total_cases"] or regressions["passed"] != regressions["total_cases"]:
        sys.exit(1)