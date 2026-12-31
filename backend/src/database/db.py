"""Backwards-compatible re-export hub for the SQLite persistence layer."""

from src.database.analytics import get_ops_analytics
from src.database.approvals import (
    create_approval_request,
    decide_approval_request,
    list_approvals,
)
from src.database.connection import (
    SLA_HOURS_BY_PRIORITY,
    TEAM_PREFIX_MAP,
    get_connection,
    get_jira_ticket_url,
)
from src.database.documents import (
    complete_document_job,
    create_document_job,
    fail_document_job,
    get_document_job,
    list_document_jobs,
)
from src.database.employees import (
    get_employee,
    get_employee_for_auth,
    get_manager_id,
    get_support_agents_with_workload,
    get_team_employee_ids,
    list_employees,
)
from src.database.feedback import (
    list_feedback,
    mark_feedback_promoted,
    save_message_feedback,
)
from src.database.leaves import (
    count_business_days,
    deduct_leave_atomic,
    find_overlapping_leave_request,
    get_leave_balances,
    get_pending_leave_days,
    normalize_leave_type,
)
from src.database.notifications import (
    count_unread_notifications,
    create_notification,
    list_notifications,
    mark_all_notifications_read,
    mark_notification_read,
    notify_users,
)
from src.database.schema import SEED_EMPLOYEES, init_db
from src.database.tickets import (
    assign_ticket_to_employee,
    create_ticket_record,
    find_duplicate_ticket,
    get_active_tickets_for_sla,
    lookup_tickets,
    mark_sla_notified,
    mark_ticket_done,
    sync_ticket_with_jira_key,
)

__all__ = [
    "TEAM_PREFIX_MAP",
    "SLA_HOURS_BY_PRIORITY",
    "SEED_EMPLOYEES",
    "get_connection",
    "get_jira_ticket_url",
    "init_db",
    "get_employee",
    "get_employee_for_auth",
    "list_employees",
    "get_support_agents_with_workload",
    "lookup_tickets",
    "find_duplicate_ticket",
    "create_ticket_record",
    "sync_ticket_with_jira_key",
    "assign_ticket_to_employee",
    "mark_ticket_done",
    "get_active_tickets_for_sla",
    "mark_sla_notified",
    "create_document_job",
    "complete_document_job",
    "fail_document_job",
    "find_overlapping_leave_request",
    "get_document_job",
    "get_pending_leave_days",
    "list_document_jobs",
    "create_approval_request",
    "list_approvals",
    "decide_approval_request",
    "get_ops_analytics",
    "get_manager_id",
    "get_team_employee_ids",
    "count_business_days",
    "deduct_leave_atomic",
    "get_leave_balances",
    "normalize_leave_type",
    "save_message_feedback",
    "list_feedback",
    "mark_feedback_promoted",
    "create_notification",
    "notify_users",
    "list_notifications",
    "count_unread_notifications",
    "mark_notification_read",
    "mark_all_notifications_read",
]