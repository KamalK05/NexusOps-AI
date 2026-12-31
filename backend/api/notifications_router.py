"""In-app notifications API routes."""

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status

from src.database.db import (
    count_unread_notifications,
    list_notifications,
    mark_all_notifications_read,
    mark_notification_read,
)
from src.security.auth import get_current_user

router = APIRouter(prefix="/api/v1/notifications", tags=["Notifications"])


@router.get("")
def get_my_notifications(
    unread_only: bool = Query(default=False),
    limit: int = Query(default=30, ge=1, le=100),
    current_user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    """Return recent notifications and unread count for the authenticated user."""
    emp_id = current_user["employee_id"]
    items = list_notifications(emp_id, unread_only=unread_only, limit=limit)
    unread_count = count_unread_notifications(emp_id)
    return {
        "items": items,
        "unread_count": unread_count,
    }


@router.post("/{notification_id}/read")
def read_notification(
    notification_id: int,
    current_user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    """Mark a single notification as read (scoped to current user)."""
    updated = mark_notification_read(notification_id, current_user["employee_id"])
    if not updated:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Notification not found.",
        )
    return {"ok": True, "notification_id": notification_id}


@router.post("/read-all")
def read_all_notifications(
    current_user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    """Mark all unread notifications as read for the current user."""
    updated_count = mark_all_notifications_read(current_user["employee_id"])
    return {"ok": True, "updated_count": updated_count}