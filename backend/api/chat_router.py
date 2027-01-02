"""Agent chat, streaming NDJSON node trace, session hydration, and feedback routes."""

import json
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import StreamingResponse
from langchain_core.messages import HumanMessage

from api.deps import get_graph, is_manager_or_admin, is_org_wide_viewer
from api.schemas import (
    ChatRequest,
    ChatResponse,
    FeedbackRequest,
    SessionStateResponse,
    TokenSummary,
)
from src.config.config import settings
from src.database.db import (
    get_team_employee_ids,
    list_feedback,
    mark_feedback_promoted,
    save_message_feedback,
)
from src.logging.logger import get_logger
from src.security.auth import get_current_user

router = APIRouter(prefix="/api/v1", tags=["Agent"])
logger = get_logger("it_ops.api.chat", settings.log_dir, settings.log_level)

NODE_LABELS: dict[str, str] = {
    "pii_guard": "Checking PII",
    "context_and_intent": "Context & Intent",
    "intent_router": "Routing intent",
    "agent_decision": "Planning action",
    "knowledge_search": "Searching knowledge base",
    "tools": "Executing tools",
    "kb_synthesis": "Synthesizing policy answer",
}


def _prepare_chat_turn(
    payload: ChatRequest,
    request: Request,
    current_user: dict[str, Any],
):
    if current_user.get("is_admin"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin accounts are restricted to monitoring, tickets, and document polishing.",
        )

    graph = get_graph(request)
    config = {"configurable": {"thread_id": payload.thread_id}}
    prev_snapshot = graph.get_state(config)
    prev_values = prev_snapshot.values if prev_snapshot and prev_snapshot.values else {}
    counts = (
        len(prev_values.get("tool_events", [])),
        len(prev_values.get("token_usage_log", [])),
        len(prev_values.get("flow_steps", [])),
    )
    graph_input: dict[str, Any] = {
        "messages": [HumanMessage(content=payload.message)],
        "employee_id": current_user["employee_id"],
    }
    return graph, config, prev_values, counts, graph_input


def _build_chat_response(
    *,
    thread_id: str,
    user_message: str,
    result: dict[str, Any],
    prev_ev_count: int,
    prev_tok_count: int,
    prev_step_count: int = 0,
) -> ChatResponse:
    all_events = result.get("tool_events", [])
    new_events = all_events[prev_ev_count:]
    new_steps = result.get("flow_steps", [])[prev_step_count:]

    ai_msgs = [
        m for m in result.get("messages", [])
        if getattr(m, "type", None) == "ai" and m.content
    ]
    reply_text = ai_msgs[-1].content if ai_msgs else "Done."

    turn_tokens = result.get("token_usage_log", [])[prev_tok_count:]
    p_sum = sum(x.get("prompt_tokens", 0) for x in turn_tokens)
    c_sum = sum(x.get("completion_tokens", 0) for x in turn_tokens)
    t_sum = sum(x.get("total_tokens", 0) for x in turn_tokens)
    if t_sum == 0:
        p_sum = max(1, len(user_message.split()))
        c_sum = max(1, len(reply_text.split()))
        t_sum = p_sum + c_sum

    token_summary = TokenSummary(
        prompt_tokens=p_sum,
        completion_tokens=c_sum,
        total_tokens=t_sum,
    )
    tools_used = list(dict.fromkeys(ev["tool_name"] for ev in new_events if ev.get("tool_name")))
    evidence_articles: list[dict[str, Any]] = []
    for ev in new_events:
        if ev.get("tool_name") == "knowledge_search":
            evidence_articles.extend((ev.get("payload") or {}).get("articles") or [])

    return ChatResponse(
        thread_id=thread_id,
        reply=reply_text,
        employee_id=result.get("employee_id"),
        last_intent=result.get("last_intent"),
        last_created_ticket=result.get("last_created_ticket"),
        tools_used=tools_used,
        token_usage=token_summary,
        token_info=token_summary,
        evidence=evidence_articles,
        new_tool_events=new_events,
        flow_steps=new_steps,
    )


def _scoped_feedback_ids(current_user: dict[str, Any]) -> list[str] | None:
    if is_org_wide_viewer(current_user):
        return None
    return get_team_employee_ids(current_user["employee_id"], include_self=True)


@router.get("/sessions/{thread_id}", response_model=SessionStateResponse)
def get_session_state(
    thread_id: str,
    request: Request,
    current_user: dict[str, Any] = Depends(get_current_user),
) -> SessionStateResponse:
    graph = get_graph(request)
    snapshot = graph.get_state({"configurable": {"thread_id": thread_id}})
    values = snapshot.values if snapshot and snapshot.values else {}

    history: list[dict[str, Any]] = []
    for msg in values.get("messages", []):
        mtype = getattr(msg, "type", None)
        if mtype == "human" and msg.content:
            history.append({"role": "user", "content": msg.content})
        elif mtype == "ai" and msg.content and not getattr(msg, "tool_calls", None):
            history.append({"role": "assistant", "content": msg.content})

    return SessionStateResponse(
        thread_id=thread_id,
        chat_history=history,
        last_tool_events=values.get("tool_events", []),
        token_usage_log=values.get("token_usage_log", []),
        flow_steps=values.get("flow_steps", []),
        last_created_ticket=values.get("last_created_ticket"),
        known_employee_id=values.get("employee_id") or current_user["employee_id"],
    )


@router.post("/chat", response_model=ChatResponse)
def chat_turn(
    payload: ChatRequest,
    request: Request,
    current_user: dict[str, Any] = Depends(get_current_user),
) -> ChatResponse:
    graph, config, prev_values, (prev_ev, prev_tok, prev_step), graph_input = _prepare_chat_turn(
        payload, request, current_user
    )
    try:
        result = graph.invoke(graph_input, config=config)
    except Exception as exc:
        logger.error("Agent invocation failed", extra={"thread_id": payload.thread_id, "error": str(exc)}, exc_info=True)
        fallback_reply = (
            "I hit a temporary error while processing your request, so your draft/state was kept. "
            "Please retry in a moment."
        )
        fallback_tokens = TokenSummary(
            prompt_tokens=max(1, len(payload.message.split())),
            completion_tokens=max(1, len(fallback_reply.split())),
            total_tokens=max(2, len(payload.message.split()) + len(fallback_reply.split())),
        )
        return ChatResponse(
            thread_id=payload.thread_id,
            reply=fallback_reply,
            employee_id=current_user["employee_id"],
            last_intent="error_fallback",
            last_created_ticket=prev_values.get("last_created_ticket"),
            tools_used=[],
            token_usage=fallback_tokens,
            token_info=fallback_tokens,
            evidence=[],
            new_tool_events=[],
            flow_steps=[],
        )

    return _build_chat_response(
        thread_id=payload.thread_id,
        user_message=payload.message,
        result=result,
        prev_ev_count=prev_ev,
        prev_tok_count=prev_tok,
        prev_step_count=prev_step,
    )


@router.post("/chat/stream")
def chat_turn_stream(
    payload: ChatRequest,
    request: Request,
    current_user: dict[str, Any] = Depends(get_current_user),
):
    graph, config, _, (prev_ev, prev_tok, prev_step), graph_input = _prepare_chat_turn(
        payload, request, current_user
    )

    def _event_gen():
        yield json.dumps({"event": "start", "label": "Starting workflow"}) + "\n"
        try:
            for chunk in graph.stream(graph_input, config=config, stream_mode="updates"):
                if isinstance(chunk, dict):
                    for node_name, node_update in chunk.items():
                        label = NODE_LABELS.get(node_name, node_name.replace("_", " ").title())
                        steps = node_update.get("flow_steps") or [] if isinstance(node_update, dict) else []
                        detail = str(steps[-1].get("message") or steps[-1].get("detail") or "") if steps else ""
                        yield json.dumps({
                            "event": "node",
                            "node": node_name,
                            "label": label,
                            "detail": detail,
                        }) + "\n"

            final_snapshot = graph.get_state(config)
            result = final_snapshot.values if final_snapshot and final_snapshot.values else {}
            final_resp = _build_chat_response(
                thread_id=payload.thread_id,
                user_message=payload.message,
                result=result,
                prev_ev_count=prev_ev,
                prev_tok_count=prev_tok,
                prev_step_count=prev_step,
            )
            yield json.dumps({"event": "completed", "response": final_resp.model_dump()}) + "\n"
        except Exception as exc:
            logger.error("Agent streaming failed", extra={"thread_id": payload.thread_id, "error": str(exc)}, exc_info=True)
            yield json.dumps({"event": "error", "error": str(exc)}) + "\n"

    return StreamingResponse(_event_gen(), media_type="application/x-ndjson")


@router.post("/chat/feedback")
def submit_chat_feedback(
    payload: FeedbackRequest,
    current_user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    return save_message_feedback(
        thread_id=payload.thread_id,
        message_index=payload.message_index,
        employee_id=current_user["employee_id"],
        user_query=payload.user_query,
        assistant_response=payload.assistant_response,
        last_intent=payload.last_intent,
        rating=payload.rating,
        comment=payload.comment,
    )


@router.get("/feedback", tags=["Observability"])
def get_chat_feedback(
    rating: int | None = Query(default=None),
    only_unpromoted: bool = Query(default=False),
    limit: int = Query(default=100, ge=1, le=500),
    current_user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    if not is_manager_or_admin(current_user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only Managers or Admins can view chat feedback.",
        )
    return {
        "items": list_feedback(
            rating=rating,
            only_unpromoted=only_unpromoted,
            employee_ids=_scoped_feedback_ids(current_user),
            limit=limit,
        )
    }


@router.post("/feedback/{feedback_id}/promote", tags=["Observability"])
def promote_chat_feedback(
    feedback_id: int,
    current_user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    if not is_manager_or_admin(current_user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only Managers or Admins can promote feedback to evals.",
        )

    items = list_feedback(employee_ids=_scoped_feedback_ids(current_user), limit=500)
    target = next((x for x in items if x.get("feedback_id") == feedback_id), None)
    if not target:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Feedback item not found or outside your team scope.",
        )
    if target.get("promoted_to_eval"):
        return {"promoted": True, "feedback_id": feedback_id, "already_promoted": True}

    backend_root = Path(__file__).resolve().parents[1]
    eval_path = backend_root / "evals" / "promoted_feedback_evals.jsonl"
    eval_path.parent.mkdir(parents=True, exist_ok=True)
    eval_case = {
        "source": "user_feedback",
        "feedback_id": feedback_id,
        "employee_id": target.get("employee_id"),
        "thread_id": target.get("thread_id"),
        "query": target.get("user_query"),
        "bad_response": target.get("assistant_response"),
        "intent": target.get("last_intent"),
        "comment": target.get("comment"),
        "promoted_by": current_user["employee_id"],
    }
    with eval_path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(eval_case) + "\n")

    mark_feedback_promoted(feedback_id)
    return {"promoted": True, "feedback_id": feedback_id, "eval_file": str(eval_path)}