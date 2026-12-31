"""SQLite persistence helpers for in-app notifications."""

from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from src.config.config import settings
from src.database.connection import get_connection


def create_notification(
    *,
    recipient_id: str,
    event_type: str,
    title: str,
    message: str,
    entity_type: str | None = None,
    entity_id: str | None = None,
    db_path: Path = settings.db_path,
) -> dict[str, Any]:
    """Insert a single in-app notification for one recipient."""
    now = datetime.now(timezone.utc).isoformat()
    with get_connection(db_path) as conn:
        cur = conn.execute(
            """
            INSERT INTO notifications (
                recipient_id, event_type, title, message,
                entity_type, entity_id, is_read, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, 0, ?)
            """,
            (recipient_id, event_type, title, message, entity_type, entity_id, now),
        )
        notification_id = cur.lastrowid
    return {
        "notification_id": notification_id,
        "recipient_id": recipient_id,
        "event_type": event_type,
        "title": title,
        "message": message,
        "entity_type": entity_type,
        "entity_id": entity_id,
        "is_read": 0,
        "created_at": now,
    }


def notify_users(
    *,
    recipient_ids: Iterable[str | None],
    event_type: str,
    title: str,
    message: str,
    entity_type: str | None = None,
    entity_id: str | None = None,
    db_path: Path = settings.db_path,
) -> int:
    """Create the same notification for multiple unique recipients."""
    unique_ids = list(dict.fromkeys(r for r in recipient_ids if r))
    if not unique_ids:
        return 0

    now = datetime.now(timezone.utc).isoformat()
    rows = [
        (rid, event_type, title, message, entity_type, entity_id, now)
        for rid in unique_ids
    ]
    with get_connection(db_path) as conn:
        conn.executemany(
            """
            INSERT INTO notifications (
                recipient_id, event_type, title, message,
                entity_type, entity_id, is_read, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, 0, ?)
            """,
            rows,
        )
    return len(rows)


def list_notifications(
    recipient_id: str,
    *,
    unread_only: bool = False,
    limit: int = 30,
    db_path: Path = settings.db_path,
) -> list[dict[str, Any]]:
    """Fetch recent notifications for a specific user."""
    query = """
        SELECT notification_id, recipient_id, event_type, title, message,
               entity_type, entity_id, is_read, created_at
        FROM notifications
        WHERE recipient_id = ?
    """
    params: list[Any] = [recipient_id]
    if unread_only:
        query += " AND is_read = 0"
    query += " ORDER BY created_at DESC, notification_id DESC LIMIT ?"
    params.append(limit)

    with get_connection(db_path) as conn:
        rows = conn.execute(query, params).fetchall()
    return [dict(r) for r in rows]


def count_unread_notifications(
    recipient_id: str,
    db_path: Path = settings.db_path,
) -> int:
    """Return unread notification count for a user."""
    with get_connection(db_path) as conn:
        row = conn.execute(
            "SELECT COUNT(*) AS cnt FROM notifications WHERE recipient_id = ? AND is_read = 0",
            (recipient_id,),
        ).fetchone()
    return int(row["cnt"]) if row else 0


def mark_notification_read(
    notification_id: int,
    recipient_id: str,
    db_path: Path = settings.db_path,
) -> bool:
    """Mark one notification as read (scoped to recipient)."""
    with get_connection(db_path) as conn:
        cur = conn.execute(
            """
            UPDATE notifications
            SET is_read = 1
            WHERE notification_id = ? AND recipient_id = ?
            """,
            (notification_id, recipient_id),
        )
    return cur.rowcount > 0


def mark_all_notifications_read(
    recipient_id: str,
    db_path: Path = settings.db_path,
) -> int:
    """Mark all unread notifications as read for a user."""
    with get_connection(db_path) as conn:
        cur = conn.execute(
            """
            UPDATE notifications
            SET is_read = 1
            WHERE recipient_id = ? AND is_read = 0
            """,
            (recipient_id,),
        )
    return cur.rowcount