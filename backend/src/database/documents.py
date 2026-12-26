"""Document polishing job persistence."""

from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from src.config.config import settings
from src.database.connection import get_connection


def create_document_job(
    job_id: str,
    original_filename: str,
    input_path: str,
    output_path: str,
    tone_target: str = "formal_corporate",
    employee_id: str | None = None,
    db_path: Path = settings.db_path,
) -> dict[str, Any]:
    created_at = datetime.now(timezone.utc).isoformat()
    clean_emp = employee_id.strip().upper() if employee_id else None
    with get_connection(db_path) as conn:
        conn.execute(
            """
            INSERT INTO document_jobs (
                job_id, employee_id, original_filename, input_path, output_path,
                tone_target, status, judge_score, grounding_verified, revision_count,
                result_json, error_message, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, 'Running', NULL, 0, 0, NULL, NULL, ?)
            """,
            (job_id, clean_emp, original_filename, input_path, output_path, tone_target, created_at),
        )
    return get_document_job(job_id, db_path=db_path) or {}


def complete_document_job(
    job_id: str,
    judge_score: float,
    grounding_verified: bool,
    revision_count: int,
    result_json: str,
    db_path: Path = settings.db_path,
) -> dict[str, Any]:
    with get_connection(db_path) as conn:
        conn.execute(
            """
            UPDATE document_jobs
            SET status = 'Completed',
                judge_score = ?,
                grounding_verified = ?,
                revision_count = ?,
                result_json = ?,
                error_message = NULL
            WHERE job_id = ?
            """,
            (judge_score, 1 if grounding_verified else 0, revision_count, result_json, job_id),
        )
    return get_document_job(job_id, db_path=db_path) or {}


def fail_document_job(
    job_id: str,
    error_message: str,
    db_path: Path = settings.db_path,
) -> dict[str, Any]:
    with get_connection(db_path) as conn:
        conn.execute(
            "UPDATE document_jobs SET status = 'Failed', error_message = ? WHERE job_id = ?",
            (error_message, job_id),
        )
    return get_document_job(job_id, db_path=db_path) or {}


def get_document_job(job_id: str, db_path: Path = settings.db_path) -> dict[str, Any] | None:
    with get_connection(db_path) as conn:
        row = conn.execute("SELECT * FROM document_jobs WHERE job_id = ?", (job_id,)).fetchone()
        return dict(row) if row else None


def list_document_jobs(limit: int = 20, db_path: Path = settings.db_path) -> list[dict[str, Any]]:
    with get_connection(db_path) as conn:
        rows = conn.execute(
            "SELECT * FROM document_jobs ORDER BY created_at DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return [dict(r) for r in rows]