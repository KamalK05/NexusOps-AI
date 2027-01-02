"""Shared API dependencies and RBAC helpers."""

from typing import Any

from fastapi import Request

from src.config.config import settings
from src.database.db import get_team_employee_ids, init_db
from src.graph import build_assistant_graph, create_sqlite_checkpointer


def get_graph(request: Request):
    graph = getattr(request.app.state, "graph", None)
    if graph is None:
        settings.configure_langsmith()
        init_db()
        checkpointer = create_sqlite_checkpointer(settings.checkpoint_db_path)
        graph = build_assistant_graph(checkpointer=checkpointer)
        request.app.state.graph = graph
    return graph


def is_manager_or_admin(user: dict[str, Any]) -> bool:
    if user.get("is_admin"):
        return True
    role = str(user.get("role_title") or "").lower()
    if any(k in role for k in ("manager", "lead", "head", "director", "ceo", "vp", "chief")):
        return True
    emp_id = user.get("employee_id")
    if emp_id:
        return bool(get_team_employee_ids(emp_id, include_self=False))
    return False


def is_org_wide_viewer(user: dict[str, Any]) -> bool:
    if user.get("is_admin"):
        return True
    role = str(user.get("role_title") or "").lower()
    return any(k in role for k in ("ceo", "chief", "vp"))