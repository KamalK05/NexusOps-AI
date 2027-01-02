"""Pure helper functions for intent detection, KB formatting, step tracing, and history summarization."""

import json
import re
import time
from typing import Any
import difflib

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langchain_core.runnables import RunnableConfig

from src.agents.prompts import SUMMARY_SYSTEM_PROMPT
from src.config.config import settings
from src.model.llm_factory import get_resilient_llm
from src.security.pii_guard import pii_redactor
from src.tools import _TICKET_VERB_RE, has_concrete_symptom_signal, polish_issue_summary

SUMMARIZE_THRESHOLD = 20
KEEP_RECENT_MESSAGES = 5

_INFO_QUERY_PREFIX_RE = re.compile(
    r"^\s*(?:hi|hello|hey)?[,\s]*(?:can|could|would|will)\s+you\s+(?:please\s+)?"
    r"(?:let\s+me\s+know|tell\s+me|explain|share|describe|provide\s+(?:details|info|information))\b"
    r"|^\s*(?:what\s+(?:is|are)|how\s+(?:do|does|can|to)|tell\s+me\s+about|info(?:rmation)?\s+(?:on|about)|guide\s+(?:for|on))\b",
    re.IGNORECASE,
)

_ACTION_VERBS = {"mark", "move", "set", "change", "update", "close", "complete", "resolve", "finish"}
_DONE_TARGETS = {"done", "closed", "close", "resolved", "resolve", "completed", "complete", "finished", "finish"}


def _fuzzy_word_in(words: list[str], targets: set[str], cutoff: float = 0.78) -> bool:
    for w in words:
        if w in targets:
            return True
        if len(w) >= 4 and difflib.get_close_matches(w, targets, n=1, cutoff=cutoff):
            return True
    return False


def _build_jira_description(
    employee_id: str,
    support_team: str,
    priority: str,
    issue_details: str,
    category: str = "General Support",
) -> str:
    cleaned_details = re.sub(
        r"^\[Agentic Triage Summary\].*?Issue Details:\s*",
        "",
        (issue_details or "").strip(),
        flags=re.DOTALL | re.IGNORECASE,
    ).strip()

    clean = polish_issue_summary(cleaned_details) or cleaned_details
    if clean and not clean.endswith("."):
        clean += "."
    emp_clean = (employee_id or "").strip().upper()
    dept_prefix = "CORPIT-*" if support_team == "IT" else "CORPHR-*"
    return (
        f"[Agentic Triage Summary]\n"
        f"- Requester Employee ID: {emp_clean}\n"
        f"- Routed Department: {support_team} ({dept_prefix})\n"
        f"- Assessed Priority: {priority}\n"
        f"- Issue Details: {clean}"
    )


def _extract_employee_id(text: str) -> str | None:
    match = re.search(r"\b(EMP\d{3,6})\b", (text or "").upper())
    return match.group(1) if match else None


def _extract_ticket_id(text: str) -> str | None:
    match = re.search(r"\b((?:CORPIT|CORPHR|SAD|HRA|OPS)-\d+)\b", (text or "").upper())
    return match.group(1) if match else None


def _parse_yes_no(text: str) -> bool | None:
    cleaned = re.sub(r"[^a-z0-9\s]", "", (text or "").strip().lower())
    tokens = set(cleaned.split())
    if tokens & {"yes", "y", "yeah", "yep", "confirm", "confirmed", "proceed", "ok", "okay", "sure"}:
        return True
    if tokens & {"no", "n", "nope", "cancel", "stop", "resolved", "fixed"}:
        return False
    return None


def _is_assigned_tickets_request(text: str) -> bool:
    low = (text or "").lower()
    return any(
        phrase in low
        for phrase in (
            "tickets assigned to me",
            "assigned to me",
            "my assigned tickets",
            "tickets assigned to",
            "fetch my tickets",
            "my tickets",
            "not marked as done",
            "not done",
            "non completed",
            "non-completed",
            "incomplete ticket",
            "open tickets",
            "open ticket",
        )
    )

def _is_completion_request(text: str) -> bool:
    t = (text or "").lower().strip()
    if any(
        phrase in t
        for phrase in (
            "mark as done",
            "mark ticket as done",
            "mark the ticket as done",
            "mark it done",
            "mark done",
            "move to done",
            "move ticket to done",
            "move the ticket to done",
            "close ticket",
            "close the ticket",
            "complete ticket",
            "complete the ticket",
            "set to done",
            "set ticket to done",
        )
    ):
        return True
    if re.search(r"\b(mark|move|set|change|update|close|complete)\b.*\b(done|closed|resolved|completed)\b", t):
        return True
    # Fuzzy match for typos like "ddone", "dne", "clsoe", "ticekt", "reslove"
    words = re.findall(r"[a-z]+", t)
    if _fuzzy_word_in(words, _ACTION_VERBS) and _fuzzy_word_in(words, _DONE_TARGETS):
        return True
    return False


def _is_informational_query(text: str) -> bool:
    """Returns True when the user is asking a general informational/KB question rather than reporting an active incident."""
    cleaned = re.sub(r"\s+", " ", (text or "").strip())
    if not cleaned or _TICKET_VERB_RE.search(cleaned):
        return False
    if re.search(r"\b(?:my|our|i\s+am|i'm|im|we\s+are|we're)\b", cleaned, re.IGNORECASE) and has_concrete_symptom_signal(cleaned):
        return False
    return bool(_INFO_QUERY_PREFIX_RE.search(cleaned))


def _is_pure_policy_query(text: str) -> bool:
    if _is_informational_query(text):
        return True
    low = (text or "").lower()
    issue_signals = (
        "vpn", "issue", "error", "problem", "not working", "stuck", "disconnect",
        "login", "sso", "okta", "outage", "crash", "troubleshoot", "bug", "down",
    )
    policy_signals = (
        "leave", "vacation", "pto", "holiday", "holidays", "payroll", "salary",
        "tax", "insurance", "benefit", "benefits", "travel", "expense", "reimbursement",
        "handbook", "conduct", "onboarding", "offboarding", "appraisal", "policy",
    )
    return any(p in low for p in policy_signals) and not any(i in low for i in issue_signals)


def _is_unresolved_issue_query(text: str) -> bool:
    if _is_pure_policy_query(text) or _is_informational_query(text):
        return False
    low = (text or "").lower()
    return any(
        kw in low
        for kw in (
            "vpn", "issue", "error", "problem", "not working", "stuck", "disconnect",
            "login", "sso", "okta", "mfa", "2fa", "password", "locked out", "certificate",
            "wifi", "wi-fi", "network", "laptop", "slack", "jira", "confluence",
            "aws", "outage", "crash", "troubleshoot",
            # New failure / access signals
            "fail", "fails", "failed", "failing", "cannot access", "can't access",
            "cant access", "unable to access", "no access", "install", "installation",
            "boot", "broken", "freeze", "frozen", "blocked", "access denied",
        )
    )


def _is_employee_details_request(text: str) -> bool:
    low = (text or "").lower()
    profile_terms = (
        "employee details", "employee info", "employee profile", "staff details",
        "phone", "mobile", "contact", "address", "email", "department", "role",
        "designation", "location", "who is emp", "details of emp", "details for emp",
    )
    return any(term in low for term in profile_terms) and not _is_completion_request(text)


def _resolve_policy_doc_url(fname: str, anchor: str | None = None, local_path: str = "") -> str | None:
    base_url = (
        getattr(settings, "policy_docs_base_url", None)
        or getattr(settings, "kb_policy_url", None)
        or getattr(settings, "docs_base_url", None)
        or ""
    ).strip()
    if base_url:
        clean_base = base_url.rstrip("/")
        clean_fname = fname.strip().lstrip("/")
        frag = f"#{anchor.strip().lstrip('#')}" if anchor else ""
        return f"{clean_base}/{clean_fname}{frag}"

    from src.knowledge.kb_viewer import build_kb_viewer_url
    raw_target = local_path.strip() or (f"{fname}#{anchor.lstrip('#')}" if anchor else fname)
    return build_kb_viewer_url(raw_target)


def _format_source_label(local_path: str) -> str:
    raw = (local_path or "").strip()
    if not raw:
        return ""
    if "#" in raw:
        base_path, anchor = raw.split("#", 1)
        fname = base_path.rstrip("/").split("/")[-1]
        clean_anchor = anchor.strip().lstrip("#")
        policy_url = _resolve_policy_doc_url(fname, clean_anchor, local_path=raw)
        anchor_text = f"[*(#{clean_anchor})*]({policy_url})" if policy_url else f"*(#{clean_anchor})*"
        return f"Source: `{fname}` {anchor_text}"
    fname = raw.rstrip("/").split("/")[-1]
    policy_url = _resolve_policy_doc_url(fname, local_path=raw)
    file_text = f"[`{fname}`]({policy_url})" if policy_url else f"`{fname}`"
    return f"Source: {file_text}"


def _sanitize_kb_body(raw_content: str) -> str:
    txt = re.sub(r"\n{3,}", "\n\n", (raw_content or "").strip())
    txt = re.sub(r"[ \t]+", " ", txt)
    lines = []
    for ln in txt.splitlines():
        s = ln.strip()
        if not s:
            continue
        if re.match(r"^#{1,6}\s+", s):
            s = re.sub(r"^#{1,6}\s+", "", s).strip("* ")
        lines.append(s)
    return " ".join(lines)

_STOPWORDS = {
    "the", "and", "for", "with", "that", "this", "from", "have", "not", "are",
    "but", "can", "will", "just", "my", "our", "your", "is", "it", "to", "in",
    "on", "of", "a", "an", "i", "am", "issue", "problem", "error", "help",
    "need", "want", "create", "ticket", "please", "facing", "getting",
}


def _filter_relevant_kb_articles(
    query: str,
    articles: list[dict[str, Any]],
    min_hybrid_score: float = 0.45,
) -> list[dict[str, Any]]:
    """Filters hybrid_kb_search results using hybrid_score + keyword overlap."""
    if not articles:
        return []
    q_tokens = {
        w for w in re.findall(r"[a-z0-9]{3,}", (query or "").lower())
        if w not in _STOPWORDS
    }
    relevant: list[dict[str, Any]] = []
    for art in articles:
        h_score = float(art.get("hybrid_score") or 0.0)
        if h_score < min_hybrid_score:
            continue
        blob = f"{art.get('topic', '')} {art.get('section', '')} {art.get('content', '')}".lower()
        if q_tokens and not any(tok in blob for tok in q_tokens):
            continue
        relevant.append(art)
    return relevant

def _format_kb_response(articles: list[dict[str, Any]], offer_ticket: bool) -> str:
    bullet_lines: list[str] = []
    for art in articles:
        topic = (art.get("topic") or "Policy").strip()
        section = (art.get("section") or "Overview").strip()
        full_text = _sanitize_kb_body(art.get("content") or "")
        title = f"**{topic}**" if section.lower() == topic.lower() else f"**{topic} — {section}**"
        sec_escaped = re.escape(section)
        full_text = re.sub(rf"^(?:{sec_escaped}\s*[:\-—]?\s*)+", "", full_text, flags=re.IGNORECASE).strip()

        src_label = _format_source_label(art.get("local_path", ""))
        detail_part = full_text if full_text else ""
        if detail_part and src_label:
            bullet_lines.append(f"- {title}: {detail_part} — {src_label}")
        elif detail_part:
            bullet_lines.append(f"- {title}: {detail_part}")
        elif src_label:
            bullet_lines.append(f"- {title} — {src_label}")
        else:
            bullet_lines.append(f"- {title}")

    if not bullet_lines:
        bullet_lines.append("- Check network/VPN connectivity, sign out and sign back in, and verify local firewall/permissions.")

    body = "Here is what I found in our local knowledge base:\n\n" + "\n".join(bullet_lines)
    if offer_ticket:
        return (
            body
            + "\n\nIf the issue still persists and you need more troubleshooting or a support ticket created, "
            "please reply **YES** or **NO**."
        )
    return body


def _estimate_tokens(text: str) -> int:
    words = len((text or "").split())
    return max(1, int(round(words * 1.25))) if (text or "").strip() else 0


def _append_step(existing_steps: list[dict[str, Any]], step_name: str, detail: str, employee_id: str | None) -> list[dict[str, Any]]:
    steps = list(existing_steps or [])
    steps.append({
        "step": step_name,
        "detail": detail,
        "employee_id": employee_id or "UNSPECIFIED",
        "timestamp": time.strftime("%H:%M:%S"),
    })
    return steps[-30:]


def _format_messages_for_summary(msgs: list[Any]) -> str:
    lines: list[str] = []
    for m in msgs:
        mtype = getattr(m, "type", type(m).__name__)
        content = getattr(m, "content", "")
        if isinstance(content, list):
            content = json.dumps(content)
        text = str(content).strip()
        if not text:
            continue
        if mtype == "human":
            lines.append(f"User: {text}")
        elif mtype == "ai" and not getattr(m, "tool_calls", None):
            lines.append(f"Assistant: {text}")
        elif mtype == "tool":
            lines.append(f"Tool({getattr(m, 'name', 'tool')}): {text[:250]}")
    return "\n".join(lines)


def _select_model_window(
    messages: list[Any],
    existing_summary: str | None,
    summarized_count: int,
    config: RunnableConfig,
) -> tuple[str | None, int, list[Any], dict[str, Any] | None]:
    total = len(messages)
    if total <= SUMMARIZE_THRESHOLD:
        return existing_summary, summarized_count, list(messages), None

    cutoff = max(0, total - KEEP_RECENT_MESSAGES)
    recent_msgs = list(messages[cutoff:])
    safe_summarized_count = min(max(0, summarized_count), cutoff)
    new_chunk = messages[safe_summarized_count:cutoff]
    if not new_chunk:
        return existing_summary, cutoff, recent_msgs, None

    transcript = _format_messages_for_summary(new_chunk)
    if not transcript.strip():
        return existing_summary, cutoff, recent_msgs, None

    t0 = time.perf_counter()
    redacted_tx = pii_redactor.redact(transcript)
    sum_llm = get_resilient_llm(temperature=0.0)
    sum_resp: AIMessage = sum_llm.invoke(
        [
            SystemMessage(content=SUMMARY_SYSTEM_PROMPT),
            HumanMessage(
                content=f"Existing Summary:\n{existing_summary or 'None'}\n\nNew Messages:\n{redacted_tx.redacted_text}"
            ),
        ],
        config=config,
    )
    latency_ms = round((time.perf_counter() - t0) * 1000, 2)
    usage = getattr(sum_resp, "usage_metadata", None) or {}
    p_tok = int(usage.get("input_tokens", 0))
    c_tok = int(usage.get("output_tokens", 0))
    t_tok = int(usage.get("total_tokens", p_tok + c_tok))
    token_entry = {
        "node": "conversation_summarizer",
        "model": settings.openai_model,
        "intent": "summarize_history",
        "prompt_tokens": p_tok,
        "completion_tokens": c_tok,
        "total_tokens": t_tok,
        "latency_ms": latency_ms,
    }
    restored_summary = pii_redactor.restore(str(sum_resp.content).strip(), redacted_tx.mapping)
    return restored_summary, cutoff, recent_msgs, token_entry

def build_agent_messages(
    *,
    system_prompt: str,
    emp_id: str | None,
    emp_profile: dict[str, Any] | None,
    grounded_ticket_ctx: str,
    updated_summary: str | None,
    window_msgs: list[Any],
) -> tuple[list[Any], dict[str, str]]:
    """Builds the context-enriched prompt stack and PII-redacts HumanMessage contents."""
    session_info = f"[Session State] Authenticated employee_id: {emp_id or 'None'}"
    if emp_profile:
        session_info += (
            f" | Name: {emp_profile.get('full_name') or 'Unknown'}"
            f" | Email: {emp_profile.get('email') or 'Unknown'}"
        )

    leave_rule = (
        "[Leave Rule] For single-day leave requests (e.g., 'on YYYY-MM-DD'), "
        "set end_date equal to start_date and submit directly without asking for an end date "
        "or adding email signature notes."
    )

    msgs_with_ctx: list[Any] = [
        SystemMessage(content=system_prompt),
        SystemMessage(content=session_info),
        SystemMessage(content=leave_rule),
    ]
    if grounded_ticket_ctx:
        msgs_with_ctx.append(SystemMessage(content=grounded_ticket_ctx))
    if updated_summary:
        msgs_with_ctx.append(SystemMessage(content=f"[Earlier Summary]\n{updated_summary}"))
    msgs_with_ctx.extend(window_msgs)

    combined_mapping: dict[str, str] = {}
    scrubbed_msgs: list[Any] = []
    for m in msgs_with_ctx:
        if isinstance(m, HumanMessage) and isinstance(m.content, str):
            r = pii_redactor.redact(m.content)
            combined_mapping.update(r.mapping)
            scrubbed_msgs.append(HumanMessage(content=r.redacted_text))
        else:
            scrubbed_msgs.append(m)

    return scrubbed_msgs, combined_mapping


def extract_token_usage(ai_resp: AIMessage) -> tuple[int, int, int]:
    """Extracts (prompt_tokens, completion_tokens, total_tokens) from LangChain AIMessage metadata."""
    usage = getattr(ai_resp, "usage_metadata", None) or {}
    resp_meta = getattr(ai_resp, "response_metadata", None) or {}
    legacy_usage = resp_meta.get("token_usage") or resp_meta.get("usage") or {}
    p_tok = int(
        usage.get("input_tokens")
        or legacy_usage.get("prompt_tokens")
        or legacy_usage.get("input_tokens")
        or 0
    )
    c_tok = int(
        usage.get("output_tokens")
        or legacy_usage.get("completion_tokens")
        or legacy_usage.get("output_tokens")
        or 0
    )
    t_tok = int(
        usage.get("total_tokens")
        or legacy_usage.get("total_tokens")
        or (p_tok + c_tok)
    )
    return p_tok, c_tok, t_tok