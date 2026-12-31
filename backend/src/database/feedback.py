"""SQLite persistence for chat message feedback (👍/👎) and eval promotion."""

from datetime import datetime, timezone
from typing import Any, Optional

from src.database.connection import get_connection


def save_message_feedback(
    *,
    thread_id: str,
    employee_id: str,
    user_query: str,
    assistant_response: str,
    rating: int,
    last_intent: Optional[str] = None,
    message_index: Optional[int] = None,
    comment: Optional[str] = None,
) -> dict[str, Any]:
    """Insert or update a thumbs-up (1) or thumbs-down (-1) rating for a chat turn."""
    created_at = datetime.now(timezone.utc).isoformat()
    with get_connection() as conn:
        if message_index is not None:
            conn.execute(
                """
                INSERT INTO message_feedback (
                    thread_id, message_index, employee_id, user_query,
                    assistant_response, last_intent, rating, comment, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(thread_id, message_index, employee_id) DO UPDATE SET
                    rating = excluded.rating,
                    comment = COALESCE(excluded.comment, message_feedback.comment),
                    last_intent = excluded.last_intent,
                    created_at = excluded.created_at
                """,
                (
                    thread_id,
                    message_index,
                    employee_id,
                    user_query,
                    assistant_response,
                    last_intent,
                    rating,
                    comment,
                    created_at,
                ),
            )
            row = conn.execute(
                """
                SELECT feedback_id, created_at, rating
                FROM message_feedback
                WHERE thread_id = ? AND message_index = ? AND employee_id = ?
                """,
                (thread_id, message_index, employee_id),
            ).fetchone()
            conn.commit()
            return dict(row)

        cur = conn.execute(
            """
            INSERT INTO message_feedback (
                thread_id, message_index, employee_id, user_query,
                assistant_response, last_intent, rating, comment, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                thread_id,
                message_index,
                employee_id,
                user_query,
                assistant_response,
                last_intent,
                rating,
                comment,
                created_at,
            ),
        )
        conn.commit()
        return {"feedback_id": cur.lastrowid, "created_at": created_at, "rating": rating}


def list_feedback(
    *,
    rating: Optional[int] = None,
    only_unpromoted: bool = False,
    employee_ids: Optional[list[str]] = None,
    limit: int = 100,
) -> list[dict[str, Any]]:
    clauses: list[str] = []
    params: list[Any] = []

    if rating in (1, -1):
        clauses.append("rating = ?")
        params.append(rating)
    if only_unpromoted:
        clauses.append("promoted_to_eval = 0")
    if employee_ids is not None:
        normalized = [e.strip().upper() for e in employee_ids if e and e.strip()]
        if not normalized:
            return []
        placeholders = ",".join("?" for _ in normalized)
        clauses.append(f"UPPER(employee_id) IN ({placeholders})")
        params.extend(normalized)

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    params.append(limit)

    with get_connection() as conn:
        rows = conn.execute(
            f"""
            SELECT feedback_id, thread_id, message_index, employee_id,
                   user_query, assistant_response, last_intent, rating,
                   comment, promoted_to_eval, created_at
            FROM message_feedback
            {where_sql}
            ORDER BY feedback_id DESC
            LIMIT ?
            """,
            params,
        ).fetchall()
    return [dict(r) for r in rows]


def mark_feedback_promoted(feedback_id: int) -> None:
    """Mark a feedback item as promoted into golden_kb_eval.json."""
    with get_connection() as conn:
        conn.execute(
            "UPDATE message_feedback SET promoted_to_eval = 1 WHERE feedback_id = ?",
            (feedback_id,),
        )
        conn.commit()