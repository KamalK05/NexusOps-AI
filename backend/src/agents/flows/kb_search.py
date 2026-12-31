"""Standalone hybrid KB search handler for issue and policy queries."""

from pathlib import Path
import re
import time
from typing import Any

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage

from src.agents.helpers import (
    _append_step,
    _estimate_tokens,
    _extract_ticket_id,
    _filter_relevant_kb_articles,
    _format_kb_response,
    _is_pure_policy_query,
    _is_unresolved_issue_query,
)
from src.config.config import settings
from src.knowledge.kb_ingestion import hybrid_kb_search
from src.knowledge.kb_viewer import read_kb_document
from src.model.llm_factory import get_resilient_llm

LIFECYCLE_ACTION_RE = re.compile(
    r"\b(start|trigger|initiate|begin|run|kick\s*off)\b.*\b(onboarding|offboarding)\b"
    r"|\b(onboard|offboard)\b\s+EMP\d+",
    re.IGNORECASE,
)

# Policy / informational phrasing should NOT trigger a ticket escalation prompt
# unless the user also mentions an explicit failure or problem symptom.
POLICY_CUE_RE = re.compile(
    r"\b(policy|policies|guideline|guidelines|handbook|rules?|procedure|sop|compliance|eligibility)\b",
    re.IGNORECASE,
)
FAILURE_CUE_RE = re.compile(
    r"\b(not\s+working|isn't\s+working|broken|fail(?:ed|ing|ure)?|error|timeout|timed?\s*out|"
    r"blocked|cannot|can't|unable\s+to|drop(?:ping|ped)?|disconnect(?:ed|ing)?|down|crash(?:ed|ing)?|"
    r"issue|problem|bug|locked\s+out|denied|stuck)\b",
    re.IGNORECASE,
)

KB_SYNTHESIS_SYSTEM_PROMPT = (
    "You are NexusOps, a corporate IT & HR assistant. "
    "Answer the user's question concisely using ONLY the provided knowledge base excerpts. "
    "Use 3 to 5 clear bullet points covering the most relevant rules, numbers, steps, or entitlements. "
    "Do NOT invent any facts not present in the excerpts. "
    "If the excerpts mention multiple leave types, steps, or limits, list them cleanly. "
    "Do NOT include raw source file links; they are rendered automatically in the UI."
)


def _is_actionable_issue(text: str) -> bool:
    """Return True only when the query describes an actual problem, not a pure policy lookup."""
    txt = (text or "").strip()
    if not txt:
        return False
    if (_is_pure_policy_query(txt) or POLICY_CUE_RE.search(txt)) and not FAILURE_CUE_RE.search(txt):
        return False
    return bool(_is_unresolved_issue_query(txt))


def _clean_source_label(art: dict[str, Any]) -> tuple[str, str]:
    """Return (display_label, relative_kb_path) without leaking local absolute paths."""
    raw = (art.get("local_path") or art.get("filename") or "").strip()
    path_no_anchor, _, anchor = raw.partition("#")
    rel_file = Path(path_no_anchor).name if path_no_anchor else "policy.md"
    kb_href = f"{rel_file}#{anchor}" if anchor else rel_file
    title = (art.get("title") or "").strip()
    display = title if (title and "/" not in title and "\\" not in title) else rel_file
    return display, kb_href


def _build_sources_block(offer_ticket: bool) -> str:
    """Keep the answer clean; ChatTab already renders clickable `#anchor` source pills."""
    if offer_ticket:
        return (
            "If these steps don't resolve your issue, would you like me to create a support ticket? "
            "Please reply **YES** or **NO**."
        )
    return ""


def _synthesize_kb_answer(
    *,
    query: str,
    articles: list[dict[str, Any]],
    offer_ticket: bool,
    logger: Any,
    emp_id: str | None,
    thread_id: str,
) -> tuple[str, dict[str, Any]]:
    """Synthesize a grounded summary from retrieved KB docs, falling back to links on error."""
    context_parts: list[str] = []
    seen_files: set[str] = set()

    for idx, art in enumerate(articles, start=1):
        display, kb_href = _clean_source_label(art)
        rel_file = kb_href.partition("#")[0]
        content = (
            art.get("content")
            or art.get("snippet")
            or art.get("page_content")
            or art.get("text")
            or ""
        ).strip()

        # If the retriever only returned a short snippet/title, load the actual KB file text
        if len(content) < 400 and rel_file not in seen_files:
            seen_files.add(rel_file)
            doc = read_kb_document(rel_file)
            if doc.get("found") and doc.get("content"):
                content = str(doc["content"]).strip()[:3500]

        if content:
            context_parts.append(f"### Document {idx}: {display}\n{content}")

    if not context_parts:
        fallback = _format_kb_response(articles, offer_ticket=offer_ticket)
        return fallback, {
            "node": "kb_synthesis_fallback",
            "model": settings.openai_model,
            "prompt_tokens": _estimate_tokens(query),
            "completion_tokens": _estimate_tokens(fallback),
            "total_tokens": _estimate_tokens(query) + _estimate_tokens(fallback),
            "latency_ms": 0.0,
        }

    context_text = "\n\n".join(context_parts)
    user_prompt = f"User question: {query}\n\nKnowledge base excerpts:\n{context_text}"

    t0 = time.perf_counter()
    try:
        llm = get_resilient_llm()
        ai_msg = llm.invoke(
            [
                SystemMessage(content=KB_SYNTHESIS_SYSTEM_PROMPT),
                HumanMessage(content=user_prompt),
            ]
        )
        latency_ms = round((time.perf_counter() - t0) * 1000, 2)
        summary = (getattr(ai_msg, "content", None) or "").strip()
        if not summary:
            raise ValueError("Empty synthesis response from LLM")

        trailing = _build_sources_block(offer_ticket=offer_ticket)
        final_text = f"{summary}\n\n{trailing}" if trailing else summary

        usage = getattr(ai_msg, "usage_metadata", None) or {}
        p_tok = int(usage.get("input_tokens") or _estimate_tokens(user_prompt))
        c_tok = int(usage.get("output_tokens") or _estimate_tokens(summary))
        t_tok = int(usage.get("total_tokens") or (p_tok + c_tok))

        return final_text, {
            "node": "kb_synthesis",
            "model": settings.openai_model,
            "prompt_tokens": p_tok,
            "completion_tokens": c_tok,
            "total_tokens": t_tok,
            "latency_ms": latency_ms,
        }
    except Exception as exc:
        latency_ms = round((time.perf_counter() - t0) * 1000, 2)
        logger.warning(
            "KB synthesis failed; falling back to formatted links",
            extra={
                "employee_id": emp_id,
                "thread_id": thread_id,
                "node": "kb_synthesis",
                "error": str(exc),
                "latency_ms": latency_ms,
            },
        )
        fallback = _format_kb_response(articles, offer_ticket=offer_ticket)
        return fallback, {
            "node": "kb_synthesis_fallback",
            "model": settings.openai_model,
            "prompt_tokens": _estimate_tokens(query),
            "completion_tokens": _estimate_tokens(fallback),
            "total_tokens": _estimate_tokens(query) + _estimate_tokens(fallback),
            "latency_ms": latency_ms,
        }


def handle_kb_search(
    *,
    latest_text: str,
    emp_id: str | None,
    thread_id: str,
    is_post_tool_return: bool,
    is_email_flow_active: bool,
    logger: Any,
    steps: list[dict[str, Any]],
    tool_events: list[dict[str, Any]],
    token_log: list[dict[str, Any]],
    route_intent: str | None = None,
) -> dict[str, Any] | None:
    if (
        is_post_tool_return
        or is_email_flow_active
        or LIFECYCLE_ACTION_RE.search(latest_text or "")
        or _extract_ticket_id(latest_text)
    ):
        return None

    # Primary path: trust the structured Pydantic intent router (typo-proof & semantic)
    if route_intent in {"policy_lookup", "incident_report"}:
        is_issue = route_intent == "incident_report"
    else:
        # Fallback path: only used if intent_router failed / returned None
        if not (
            _is_unresolved_issue_query(latest_text)
            or _is_pure_policy_query(latest_text)
            or POLICY_CUE_RE.search(latest_text or "")
        ):
            return None
        is_issue = _is_actionable_issue(latest_text)

    t_kb = time.perf_counter()
    raw_articles = hybrid_kb_search(query=latest_text, top_k=3)
    articles = _filter_relevant_kb_articles(
        query=latest_text,
        articles=raw_articles,
        min_hybrid_score=0.55,
    )
    kb_latency_ms = round((time.perf_counter() - t_kb) * 1000, 2)
    tool_events.append({
        "tool_name": "knowledge_search",
        "tool_call_id": f"kb-{int(time.time() * 1000)}",
        "payload": {
            "found": len(articles) > 0,
            "retrieval_mode": "hybrid_cosine_bm25",
            "raw_count": len(raw_articles),
            "filtered_count": len(articles),
            "articles": articles,
        },
    })
    logger.info(
        "knowledge_search completed",
        extra={
            "employee_id": emp_id,
            "thread_id": thread_id,
            "node": "agent_decision",
            "tool": "knowledge_search",
            "latency_ms": kb_latency_ms,
        },
    )
    steps = _append_step(
        steps,
        "knowledge_search",
        f"Retrieved {len(articles)} relevant local KB guides (from {len(raw_articles)} candidates)",
        emp_id,
    )

    if not articles:
        if is_issue:
            response_text = (
                "I couldn't find a specific troubleshooting guide for this issue in our local knowledge base. "
                "Would you like me to create a support ticket for it? Please reply **YES** or **NO**."
            )
        else:
            response_text = (
                "I couldn't find a matching policy or guide for that in our local knowledge base. "
                "Try rephrasing your question, or let me know if you'd like to raise a support ticket."
            )
        token_log.append({
            "node": "deterministic_workflow",
            "model": settings.openai_model,
            "prompt_tokens": _estimate_tokens(latest_text),
            "completion_tokens": _estimate_tokens(response_text),
            "total_tokens": _estimate_tokens(latest_text) + _estimate_tokens(response_text),
            "latency_ms": 0.0,
        })
    else:
        response_text, synth_tokens = _synthesize_kb_answer(
            query=latest_text,
            articles=articles,
            offer_ticket=is_issue,
            logger=logger,
            emp_id=emp_id,
            thread_id=thread_id,
        )
        token_log.append(synth_tokens)

    if is_issue:
        return {
            "messages": [AIMessage(content=response_text)],
            "pending_escalation": {
                "stage": "awaiting_yes_no",
                "initial_query": latest_text,
                "employee_id": emp_id,
                "kb_checked": True,
            },
            "tool_events": tool_events[-25:],
            "token_usage_log": token_log[-30:],
            "flow_steps": steps,
            "last_intent": "troubleshooting_yes_no_prompt",
        }

    return {
        "messages": [AIMessage(content=response_text)],
        "pending_escalation": None,
        "tool_events": tool_events[-25:],
        "token_usage_log": token_log[-30:],
        "flow_steps": steps,
        "last_intent": "policy_lookup_answered",
    }