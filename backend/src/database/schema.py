"""SQLite schema creation, migrations, and employee seed data."""

import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from src.config.config import settings
from src.database.connection import get_connection, hash_default_password

SEED_EMPLOYEES = [
    ("CEO001", "Kamal Kant", "kamalkantshrivastava@gmail.com", "+91-9876500001", "Executive Floor, Bengaluru", "Executive", "CEO", "Bengaluru", 0, 1, None, "male", 0),
    ("ADMIN001", "System Admin", "kamalkantshrivastava@gmail.com", "+91-9876543200", "Tower A, Prestige Tech Vista, Bellandur, Bengaluru, Karnataka 560103", "Operations", "Platform Administrator", "Bengaluru", 0, 1, None, "male", 1),
    ("ITMGR01", "Vivek Sen", "kamalkantshrivastava@gmail.com", "+91-9876500002", "Block B, Bengaluru", "IT", "IT Manager", "Bengaluru", 1, 1, None, "male", 0),
    ("HRMGR01", "Garima Gulati", "garimagulati018@gmail.com", "+91-9876500003", "Block A, Bengaluru", "HR", "HR Manager", "Bengaluru", 1, 1, None, "female", 0),
    ("EMP0001", "Anas Kamil", "kamalkantshrivastava@gmail.com", "+91-9876543210", "Flat 402, Prestige Tech Vista, Bellandur, Bengaluru, Karnataka 560103", "Engineering", "Senior Software Engineer", "Bengaluru", 0, 1, None, "male", 0),
    ("EMP0002", "Pratibha Mishra", "garimagulati018@gmail.com", "+91-9876543211", "Villa 18, Palm Meadows, Whitefield, Bengaluru, Karnataka 560066", "HR", "HR Operations Specialist", "Bengaluru", 1, 1, None, "female", 0),
    ("EMP0003", "Piyush Shrivastava", "piyushshri212@gmail.com", "+91-9876543212", "B-704, Brigade Metropolis, Mahadevapura, Bengaluru, Karnataka 560048", "IT", "IT Systems Engineer", "Bengaluru", 1, 1, None, "male", 0),
    ("ITSUP01", "Sashi Karan", "piyushshri212@gmail.com", "+91-9876500004", "Block B, Pune", "IT", "IT Support Engineer", "Pune", 1, 1, None, "male", 0),
]

# Tuple order: (employee_id, manager_id, relationship_type)
SEED_REPORTING_LINES = [
    ("ADMIN001", "CEO001", "PRIMARY"),
    ("ITMGR01", "CEO001", "PRIMARY"),
    ("HRMGR01", "CEO001", "PRIMARY"),
    ("EMP0001", "ITMGR01", "PRIMARY"),
    ("EMP0003", "ITMGR01", "PRIMARY"),
    ("ITSUP01", "ITMGR01", "PRIMARY"),
    ("EMP0002", "HRMGR01", "PRIMARY"),
]


def _ensure_schema_columns(conn: sqlite3.Connection) -> None:
    """Applies non-destructive column additions if upgrading an existing SQLite DB."""
    emp_cols = {row["name"] for row in conn.execute("PRAGMA table_info(employees)").fetchall()}
    for col, ddl in (
        ("phone_number", "TEXT NOT NULL DEFAULT ''"),
        ("address", "TEXT NOT NULL DEFAULT ''"),
        ("jira_account_id", "TEXT"),
        ("gender", "TEXT NOT NULL DEFAULT 'other'"),
        ("password_hash", "TEXT"),
        ("is_admin", "INTEGER NOT NULL DEFAULT 0"),
    ):
        if col not in emp_cols:
            conn.execute(f"ALTER TABLE employees ADD COLUMN {col} {ddl}")

    ticket_cols = {row["name"] for row in conn.execute("PRAGMA table_info(tickets)").fetchall()}
    for col in ("jira_issue_key", "sla_due_at", "sla_warning_sent_at", "sla_breach_sent_at"):
        if col not in ticket_cols:
            conn.execute(f"ALTER TABLE tickets ADD COLUMN {col} TEXT")

    for emp_id, _name, _email, phone, addr, _dept, _role, _loc, _agent, _work, _jira, gender, is_admin in SEED_EMPLOYEES:
        conn.execute(
            """
            UPDATE employees
            SET phone_number = CASE WHEN COALESCE(phone_number, '') = '' THEN ? ELSE phone_number END,
                address = CASE WHEN COALESCE(address, '') = '' THEN ? ELSE address END,
                gender = CASE WHEN COALESCE(gender, '') IN ('', 'other') THEN ? ELSE gender END,
                is_admin = ?
            WHERE employee_id = ?
            """,
            (phone, addr, gender, is_admin, emp_id),
        )

    missing_pw = conn.execute(
        "SELECT employee_id FROM employees WHERE password_hash IS NULL OR password_hash = ''"
    ).fetchall()
    if missing_pw:
        pw_hash = hash_default_password()
        conn.executemany(
            "UPDATE employees SET password_hash = ? WHERE employee_id = ?",
            [(pw_hash, r["employee_id"]) for r in missing_pw],
        )


def init_db(db_path: Path = settings.db_path) -> None:
    """Creates SQLite tables, indexes, and seeds employee, reporting, and leave balance records."""
    with get_connection(db_path) as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS employees (
                employee_id TEXT PRIMARY KEY,
                full_name TEXT NOT NULL,
                email TEXT NOT NULL,
                phone_number TEXT NOT NULL DEFAULT '',
                address TEXT NOT NULL DEFAULT '',
                department TEXT NOT NULL,
                role_title TEXT NOT NULL,
                location TEXT NOT NULL,
                is_support_agent INTEGER NOT NULL DEFAULT 0,
                is_working_today INTEGER NOT NULL DEFAULT 1,
                jira_account_id TEXT,
                gender TEXT NOT NULL DEFAULT 'other',
                password_hash TEXT,
                is_admin INTEGER NOT NULL DEFAULT 0
            );

            CREATE TABLE IF NOT EXISTS employee_reporting (
                employee_id TEXT NOT NULL,
                manager_id TEXT NOT NULL,
                relationship_type TEXT NOT NULL DEFAULT 'PRIMARY',
                is_active INTEGER NOT NULL DEFAULT 1,
                PRIMARY KEY (employee_id, manager_id, relationship_type),
                FOREIGN KEY (employee_id) REFERENCES employees(employee_id),
                FOREIGN KEY (manager_id) REFERENCES employees(employee_id)
            );

            CREATE TABLE IF NOT EXISTS tickets (
                ticket_id TEXT PRIMARY KEY,
                employee_id TEXT NOT NULL,
                support_team TEXT NOT NULL,
                category TEXT NOT NULL,
                priority TEXT NOT NULL,
                subject TEXT NOT NULL,
                description TEXT NOT NULL,
                status TEXT NOT NULL,
                assigned_to TEXT,
                assignment_reason TEXT,
                created_at TEXT NOT NULL,
                jira_issue_key TEXT,
                sla_due_at TEXT,
                sla_warning_sent_at TEXT,
                sla_breach_sent_at TEXT,
                FOREIGN KEY (employee_id) REFERENCES employees(employee_id),
                FOREIGN KEY (assigned_to) REFERENCES employees(employee_id)
            );

            CREATE TABLE IF NOT EXISTS document_jobs (
                job_id TEXT PRIMARY KEY,
                employee_id TEXT,
                original_filename TEXT NOT NULL,
                input_path TEXT NOT NULL,
                output_path TEXT NOT NULL,
                tone_target TEXT NOT NULL DEFAULT 'formal_corporate',
                status TEXT NOT NULL,
                judge_score REAL,
                grounding_verified INTEGER NOT NULL DEFAULT 0,
                revision_count INTEGER NOT NULL DEFAULT 0,
                result_json TEXT,
                error_message TEXT,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS pending_approvals (
                approval_id TEXT PRIMARY KEY,
                requester_id TEXT NOT NULL,
                approver_id TEXT NOT NULL,
                request_type TEXT NOT NULL,
                title TEXT NOT NULL,
                justification TEXT NOT NULL,
                payload_json TEXT NOT NULL DEFAULT '{}',
                status TEXT NOT NULL DEFAULT 'PENDING',
                decision_comment TEXT,
                created_at TEXT NOT NULL,
                decided_at TEXT,
                FOREIGN KEY (requester_id) REFERENCES employees(employee_id),
                FOREIGN KEY (approver_id) REFERENCES employees(employee_id)
            );

            CREATE TABLE IF NOT EXISTS leave_balances (
                employee_id TEXT NOT NULL,
                year INTEGER NOT NULL,
                leave_type TEXT NOT NULL,
                allocated_days REAL NOT NULL,
                used_days REAL NOT NULL DEFAULT 0.0,
                PRIMARY KEY (employee_id, year, leave_type),
                FOREIGN KEY (employee_id) REFERENCES employees(employee_id)
            );

            CREATE TABLE IF NOT EXISTS leave_transactions (
                tx_id INTEGER PRIMARY KEY AUTOINCREMENT,
                employee_id TEXT NOT NULL,
                year INTEGER NOT NULL,
                leave_type TEXT NOT NULL,
                days_delta REAL NOT NULL,
                approval_id TEXT UNIQUE,
                reason TEXT,
                created_at TEXT NOT NULL,
                FOREIGN KEY (employee_id) REFERENCES employees(employee_id)
            );

            CREATE TABLE IF NOT EXISTS message_feedback (
                feedback_id INTEGER PRIMARY KEY AUTOINCREMENT,
                thread_id TEXT NOT NULL,
                message_index INTEGER,
                employee_id TEXT NOT NULL,
                user_query TEXT NOT NULL,
                assistant_response TEXT NOT NULL,
                last_intent TEXT,
                rating INTEGER NOT NULL CHECK (rating IN (-1, 1)),  -- 1 = thumbs up, -1 = thumbs down
                comment TEXT,
                promoted_to_eval INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS notifications (
                notification_id INTEGER PRIMARY KEY AUTOINCREMENT,
                recipient_id TEXT NOT NULL,
                event_type TEXT NOT NULL,
                title TEXT NOT NULL,
                message TEXT NOT NULL,
                entity_type TEXT,
                entity_id TEXT,
                is_read INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                FOREIGN KEY (recipient_id) REFERENCES employees(employee_id)
            );

            CREATE INDEX IF NOT EXISTS idx_reporting_manager ON employee_reporting(manager_id, is_active);
            CREATE INDEX IF NOT EXISTS idx_reporting_employee ON employee_reporting(employee_id, is_active);
            CREATE INDEX IF NOT EXISTS idx_tickets_employee_id ON tickets(employee_id);
            CREATE INDEX IF NOT EXISTS idx_tickets_assigned_to ON tickets(assigned_to);
            CREATE INDEX IF NOT EXISTS idx_tickets_team_status ON tickets(support_team, status);
            CREATE INDEX IF NOT EXISTS idx_doc_jobs_created ON document_jobs(created_at DESC);
            CREATE INDEX IF NOT EXISTS idx_approvals_approver_status ON pending_approvals(approver_id, status);
            CREATE INDEX IF NOT EXISTS idx_approvals_requester ON pending_approvals(requester_id);
            CREATE INDEX IF NOT EXISTS idx_leave_tx_emp_year ON leave_transactions(employee_id, year);
            CREATE INDEX IF NOT EXISTS idx_feedback_rating ON message_feedback (rating, promoted_to_eval, created_at);
            CREATE UNIQUE INDEX IF NOT EXISTS idx_feedback_unique_turn ON message_feedback (thread_id, message_index, employee_id);
            CREATE INDEX IF NOT EXISTS idx_notifications_recipient ON notifications(recipient_id, is_read, created_at DESC);
            """
        )
        _ensure_schema_columns(conn)

        pw_hash = hash_default_password()
        seed_rows = [(*emp, pw_hash) for emp in SEED_EMPLOYEES]
        conn.executemany(
            """
            INSERT OR IGNORE INTO employees (
                employee_id, full_name, email, phone_number, address,
                department, role_title, location,
                is_support_agent, is_working_today, jira_account_id,
                gender, is_admin, password_hash
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            seed_rows,
        )
        conn.executemany(
            """
            INSERT OR IGNORE INTO employee_reporting (
                employee_id, manager_id, relationship_type, is_active
            ) VALUES (?, ?, ?, 1)
            """,
            SEED_REPORTING_LINES,
        )

        # Seed annual leave balances matching leave_pto_attendance_policy.md (18 PL, 12 CSL)
        current_year = datetime.now(timezone.utc).year
        leave_seeds = []
        for emp in SEED_EMPLOYEES:
            emp_id = emp[0]
            for yr in (current_year, current_year + 1):
                leave_seeds.append((emp_id, yr, "PL", 18.0, 0.0))
                leave_seeds.append((emp_id, yr, "CSL", 12.0, 0.0))
        conn.executemany(
            """
            INSERT OR IGNORE INTO leave_balances (
                employee_id, year, leave_type, allocated_days, used_days
            ) VALUES (?, ?, ?, ?, ?)
            """,
            leave_seeds,
        )