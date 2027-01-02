"""HITL document polishing and download routes."""

import json
import uuid
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Body, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, StreamingResponse

from src.database.db import (
    complete_document_job,
    create_document_job,
    fail_document_job,
    get_document_job,
    list_document_jobs,
)
from src.logging.logger import get_logger
from src.config.config import settings
from src.security.auth import get_current_user
from src.workflows.doc_io import SUPPORTED_EXTENSIONS
from src.workflows.doc_refiner import (
    run_document_polishing_workflow,
    stream_execute_phase,
    stream_plan_phase,
)

router = APIRouter(prefix="/api/v1/documents", tags=["Documents"])
logger = get_logger("it_ops.api.documents", settings.log_dir, settings.log_level)


@router.post("/plan/stream")
async def stream_document_plan(
    file: UploadFile = File(...),
    tone_target: str = Form(default="formal_corporate"),
    employee_id: str | None = Form(default=None),
    current_user: dict[str, Any] = Depends(get_current_user),
):
    orig_name = Path(file.filename or "document.txt").name
    ext = Path(orig_name).suffix.lower()
    if ext not in SUPPORTED_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported file type '{ext}'. Allowed: {', '.join(sorted(SUPPORTED_EXTENSIONS))}",
        )

    effective_emp_id = current_user["employee_id"]
    job_id = f"doc-{uuid.uuid4().hex[:8]}"
    job_dir = Path("data/uploads") / job_id
    job_dir.mkdir(parents=True, exist_ok=True)
    input_path = job_dir / f"input{ext}"
    output_path = job_dir / f"polished_{orig_name}"
    input_path.write_bytes(await file.read())

    job_rec = create_document_job(
        job_id=job_id,
        original_filename=orig_name,
        input_path=str(input_path),
        output_path=str(output_path),
        tone_target=tone_target,
        employee_id=effective_emp_id,
    )

    def _event_gen():
        yield json.dumps({"event": "job_created", "job": job_rec}) + "\n"
        try:
            for ev in stream_plan_phase(
                job_id=job_id,
                file_path=input_path,
                output_path=output_path,
                tone_target=tone_target,
                employee_id=effective_emp_id,
            ):
                yield json.dumps(ev) + "\n"
        except Exception as exc:
            fail_document_job(job_id, str(exc))
            yield json.dumps({"event": "error", "job_id": job_id, "error": str(exc)}) + "\n"

    return StreamingResponse(_event_gen(), media_type="application/x-ndjson")


@router.post("/{job_id}/execute/stream")
def stream_document_execute(
    job_id: str,
    payload: dict[str, Any] = Body(default={"approved": True}),
    current_user: dict[str, Any] = Depends(get_current_user),
):
    job = get_document_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail=f"Document job '{job_id}' not found.")

    approved = bool(payload.get("approved", True))
    edited_plan = payload.get("edit_plan") if isinstance(payload.get("edit_plan"), list) else None
    notes = str(payload.get("notes") or "")

    def _event_gen():
        try:
            for ev in stream_execute_phase(
                job_id=job_id,
                approved=approved,
                edited_plan=edited_plan,
                notes=notes,
            ):
                if ev.get("event") in {"completed", "cancelled"}:
                    res = ev.get("state") or {}
                    if not approved:
                        fail_document_job(job_id, "Plan rejected by human reviewer.")
                        yield json.dumps({"event": "cancelled", "job_id": job_id}) + "\n"
                        return

                    summary_payload = {
                        "edit_plan": res.get("edit_plan", []),
                        "judge_score": res.get("judge_score", 0.0),
                        "judge_rationale": res.get("judge_rationale", ""),
                        "grounding_verified": res.get("grounding_verified", False),
                        "grounding_issues": res.get("grounding_issues", []),
                        "revision_count": res.get("revision_count", 1),
                        "diff_summary": res.get("diff_summary", []),
                        "step_trace": res.get("step_trace", []),
                        "token_usage_log": res.get("token_usage_log", []),
                        "original_text": res.get("original_text", ""),
                        "polished_text": res.get("current_draft", ""),
                    }
                    updated_job = complete_document_job(
                        job_id=job_id,
                        judge_score=float(res.get("judge_score", 0.0)),
                        grounding_verified=bool(res.get("grounding_verified", False)),
                        revision_count=int(res.get("revision_count", 1)),
                        result_json=json.dumps(summary_payload),
                    )
                    yield json.dumps({"event": "completed", "job": updated_job, "details": summary_payload}) + "\n"
                else:
                    yield json.dumps(ev) + "\n"
        except Exception as exc:
            fail_document_job(job_id, str(exc))
            yield json.dumps({"event": "error", "job_id": job_id, "error": str(exc)}) + "\n"

    return StreamingResponse(_event_gen(), media_type="application/x-ndjson")


@router.post("/polish")
async def polish_uploaded_document(
    file: UploadFile = File(...),
    tone_target: str = Form(default="formal_corporate"),
    employee_id: str | None = Form(default=None),
    current_user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    orig_name = Path(file.filename or "document.txt").name
    ext = Path(orig_name).suffix.lower()
    if ext not in SUPPORTED_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported file type '{ext}'. Allowed: {', '.join(sorted(SUPPORTED_EXTENSIONS))}",
        )

    effective_emp_id = current_user["employee_id"]
    job_id = f"doc-{uuid.uuid4().hex[:8]}"
    job_dir = Path("data/uploads") / job_id
    job_dir.mkdir(parents=True, exist_ok=True)
    input_path = job_dir / f"input{ext}"
    output_path = job_dir / f"polished_{orig_name}"
    input_path.write_bytes(await file.read())

    create_document_job(
        job_id=job_id,
        original_filename=orig_name,
        input_path=str(input_path),
        output_path=str(output_path),
        tone_target=tone_target,
        employee_id=effective_emp_id,
    )

    try:
        res = run_document_polishing_workflow(
            job_id=job_id,
            file_path=input_path,
            output_path=output_path,
            tone_target=tone_target,
            employee_id=effective_emp_id,
        )
        summary_payload = {
            "edit_plan": res.get("edit_plan", []),
            "judge_score": res.get("judge_score", 0.0),
            "judge_rationale": res.get("judge_rationale", ""),
            "grounding_verified": res.get("grounding_verified", False),
            "grounding_issues": res.get("grounding_issues", []),
            "revision_count": res.get("revision_count", 1),
            "diff_summary": res.get("diff_summary", []),
            "step_trace": res.get("step_trace", []),
            "token_usage_log": res.get("token_usage_log", []),
            "original_text": res.get("original_text", ""),
            "polished_text": res.get("current_draft", ""),
        }
        job_rec = complete_document_job(
            job_id=job_id,
            judge_score=float(res.get("judge_score", 0.0)),
            grounding_verified=bool(res.get("grounding_verified", False)),
            revision_count=int(res.get("revision_count", 1)),
            result_json=json.dumps(summary_payload),
        )
        return {"job": job_rec, "details": summary_payload}
    except Exception as exc:
        fail_document_job(job_id, str(exc))
        logger.error("Document polishing failed", extra={"job_id": job_id, "error": str(exc)}, exc_info=True)
        raise HTTPException(status_code=500, detail=f"Document polishing error: {exc}") from exc


@router.get("")
def get_recent_document_jobs(
    limit: int = Query(default=20, ge=1, le=100),
    current_user: dict[str, Any] = Depends(get_current_user),
) -> list[dict[str, Any]]:
    return list_document_jobs(limit=limit)


@router.get("/{job_id}")
def get_document_job_details(
    job_id: str,
    current_user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    job = get_document_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail=f"Document job '{job_id}' not found.")
    details = json.loads(job["result_json"]) if job.get("result_json") else {}
    return {"job": job, "details": details}


@router.get("/{job_id}/download")
def download_polished_document(
    job_id: str,
    current_user: dict[str, Any] = Depends(get_current_user),
):
    job = get_document_job(job_id)
    if not job or job.get("status") != "Completed":
        raise HTTPException(status_code=404, detail="Polished document not ready or job not found.")
    out_path = Path(job["output_path"])
    if not out_path.exists():
        raise HTTPException(status_code=404, detail="Polished file missing from storage.")
    return FileResponse(
        path=str(out_path),
        filename=out_path.name,
        media_type="application/octet-stream",
    )