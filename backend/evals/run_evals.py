"""Offline Evaluation Suite for NexusOps Hybrid RAG Retrieval (Hit@K & MRR).

Run from repo root:
    python evals/run_evals.py
"""

import json
import sys
import tempfile
from pathlib import Path
from unittest.mock import MagicMock, patch
from langchain_core.messages import AIMessage, HumanMessage
from src.agents.nodes import agent_decision_node

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.knowledge.kb_ingestion import DeterministicHashEmbeddings, hybrid_kb_search


def run_retrieval_eval(top_k: int = 3) -> dict:
    golden_path = Path(__file__).resolve().parent / "golden_kb_eval.json"
    cases = json.loads(golden_path.read_text(encoding="utf-8"))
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

def run_routing_eval() -> dict:
    """Offline eval checking that self-service prompts & follow-ups bypass KB search."""
    cases = [
        {
            "name": "leave_policy_uses_kb",
            "messages": [HumanMessage(content="What is the policy for leave, PTO, and attendance?")],
            "expect_kb": True,
        },
        {
            "name": "apply_leave_bypasses_kb",
            "messages": [HumanMessage(content="Apply for 2 days of Casual Leave from 2027-02-04 to 2027-02-07 for a family event")],
            "expect_kb": False,
        },
        {
            "name": "followup_leave_details_bypasses_kb",
            "messages": [
                HumanMessage(content="I want to apply for leave."),
                AIMessage(content="Please provide the following details to submit your leave request:\n1. Leave Type"),
                HumanMessage(content="Casual Leave, 2027-01-26, 2027-01-27, Family Event."),
            ],
            "expect_kb": False,
        },
        {
            "name": "leave_balance_bypasses_kb",
            "messages": [HumanMessage(content="Check my leave balance for 2027.")],
            "expect_kb": False,
        },
        {
            "name": "expense_claim_bypasses_kb",
            "messages": [HumanMessage(content="I want to submit an expense reimbursement claim.")],
            "expect_kb": False,
        },
        {
            "name": "hr_letter_bypasses_kb",
            "messages": [HumanMessage(content="I need an Employment Verification letter.")],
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


if __name__ == "__main__":
    run_retrieval_eval(top_k=3)
    run_routing_eval()
