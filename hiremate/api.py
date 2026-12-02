"""FastAPI backend for the HireMate dashboard.

Run locally:  uvicorn hiremate.api:app --reload
"""

import logging
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

from fastapi import BackgroundTasks, FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from langgraph.types import Command
from pydantic import BaseModel, EmailStr, Field, TypeAdapter, ValidationError, field_validator

from hiremate import config, store
from hiremate.graph import get_graph
from hiremate.pdf import MAX_BYTES, ResumePDFError, extract_resume_text
from hiremate.rag import index_jobs, load_jobs, seed_jobs, unindex_jobs

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("hiremate")

FRONTEND_DIST = Path(__file__).resolve().parent.parent / "frontend" / "dist"


@asynccontextmanager
async def lifespan(_: FastAPI):
    store.init_db()
    log.info("Indexed %d open jobs in pgvector", seed_jobs())
    get_graph()  # creates the checkpoint tables
    yield


app = FastAPI(title="HireMate AI", version="1.0.0", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


# --------------------------------------------------------------------------------------
# Graph helpers
# --------------------------------------------------------------------------------------
def _config(thread_id: str, name: str = "") -> dict:
    return {
        "configurable": {"thread_id": thread_id},
        "run_name": "hiremate_workflow",
        "tags": ["hiremate", "dashboard"],
        "metadata": {"thread_id": thread_id, "candidate": name},
    }


def _sync_status(thread_id: str) -> None:
    """Copy the latest checkpoint status into the applications index table."""
    snapshot = get_graph().get_state(_config(thread_id))
    values = snapshot.values
    match = values.get("match") or {}
    if snapshot.interrupts:
        step = snapshot.interrupts[0].value["step"]
        status = "awaiting_shortlist_approval" if step == "shortlist" else "awaiting_email_approval"
    else:
        status = values.get("status", "processing")
    store.update_application(
        thread_id,
        status=status,
        job_id=match.get("job_id"),
        job_title=match.get("job_title"),
        match_score=match.get("match_score"),
        error=None,
    )


def _run(thread_id: str, payload, name: str = "") -> None:
    try:
        get_graph().invoke(payload, _config(thread_id, name))
        _sync_status(thread_id)
    except Exception as exc:  # noqa: BLE001
        log.exception("Workflow %s failed", thread_id)
        store.update_application(thread_id, status="error", error=str(exc)[:500])


# --------------------------------------------------------------------------------------
# API
# --------------------------------------------------------------------------------------
class ApplicationIn(BaseModel):
    candidate_name: str = Field(min_length=1, max_length=120)
    candidate_email: EmailStr
    resume: str = Field(min_length=50, max_length=20000)


class Decision(BaseModel):
    action: Literal["approve", "edit", "reject"]
    note: str | None = None
    # shortlist edits
    job_id: str | None = None
    match_score: int | None = Field(default=None, ge=0, le=100)
    # email edits
    subject: str | None = None
    body: str | None = None


@app.get("/api/health")
def health():
    return {"ok": True, "llm": config.LLM_MODEL, "supervisor_mode": config.SUPERVISOR_MODE}


# --------------------------------------------------------------------------------------
# Jobs (recruiters add / edit / close roles from the dashboard)
# --------------------------------------------------------------------------------------
Seniority = Literal["Junior", "Mid-level", "Mid-Senior", "Senior", "Lead"]


class JobIn(BaseModel):
    title: str = Field(min_length=2, max_length=120)
    department: str = Field(min_length=1, max_length=80)
    location: str = Field(min_length=1, max_length=120)
    seniority: Seniority
    min_years: int = Field(ge=0, le=40)
    required_skills: list[str] = Field(min_length=1, max_length=30)
    nice_to_have: list[str] = Field(default_factory=list, max_length=30)
    description: str = Field(min_length=20, max_length=4000)

    @field_validator("title", "department", "location", "description")
    @classmethod
    def _strip(cls, value: str) -> str:
        return value.strip()

    @field_validator("required_skills", "nice_to_have")
    @classmethod
    def _clean_skills(cls, skills: list[str]) -> list[str]:
        seen, cleaned = set(), []
        for skill in (s.strip() for s in skills):
            if skill and len(skill) <= 80 and skill.lower() not in seen:
                seen.add(skill.lower())
                cleaned.append(skill)
        return cleaned


def _require_job(job_id: str) -> dict:
    job = store.get_job(job_id)
    if not job:
        raise HTTPException(404, "Job not found")
    return job


@app.get("/api/jobs")
def jobs(include_closed: bool = False):
    return load_jobs(include_closed)


@app.post("/api/jobs", status_code=201)
def create_job(body: JobIn):
    if not body.required_skills:
        raise HTTPException(422, "Add at least one required skill.")
    job = store.insert_job(body.model_dump())
    index_jobs([job])  # searchable by the matcher immediately
    return job


@app.put("/api/jobs/{job_id}")
def edit_job(job_id: str, body: JobIn):
    _require_job(job_id)
    if not body.required_skills:
        raise HTTPException(422, "Add at least one required skill.")
    job = store.update_job(job_id, body.model_dump())
    if job["status"] == "open":
        index_jobs([job])  # re-embed with the new requirements
    return job


@app.post("/api/jobs/{job_id}/close")
def close_job(job_id: str):
    _require_job(job_id)
    job = store.set_job_status(job_id, "closed")
    unindex_jobs([job_id])  # the matcher can no longer pick it
    return job


@app.post("/api/jobs/{job_id}/reopen")
def reopen_job(job_id: str):
    _require_job(job_id)
    job = store.set_job_status(job_id, "open")
    index_jobs([job])
    return job


def _start(body: ApplicationIn, background: BackgroundTasks, extra: dict | None = None) -> dict:
    thread_id = str(uuid.uuid4())
    store.create_application(thread_id, body.candidate_name, body.candidate_email)
    payload = body.model_dump(mode="json") | {"history": []} | (extra or {})
    background.add_task(_run, thread_id, payload, body.candidate_name)
    return {"thread_id": thread_id, "status": "processing"}


@app.post("/api/applications", status_code=202)
def create_application(body: ApplicationIn, background: BackgroundTasks):
    """Start a workflow from a pasted plain-text resume."""
    return _start(body, background)


_email = TypeAdapter(EmailStr)


@app.post("/api/applications/upload", status_code=202)
def upload_application(
    background: BackgroundTasks,
    candidate_name: str = Form(..., min_length=1, max_length=120),
    candidate_email: str = Form(...),
    resume_pdf: UploadFile = File(..., description="Resume as a text-based PDF (max 5 MB)"),
):
    """Start a workflow from an uploaded PDF resume."""
    try:
        email = _email.validate_python(candidate_email)
    except ValidationError:
        raise HTTPException(422, "Please enter a valid email address.")
    if not (resume_pdf.filename or "").lower().endswith(".pdf"):
        raise HTTPException(415, "Please upload the resume as a .pdf file.")
    data = resume_pdf.file.read(MAX_BYTES + 1)
    try:
        text = extract_resume_text(data)
    except ResumePDFError as exc:
        raise HTTPException(422, str(exc))
    body = ApplicationIn(candidate_name=candidate_name, candidate_email=email, resume=text)
    return _start(body, background, {"resume_filename": resume_pdf.filename})


@app.get("/api/applications")
def list_applications(status: str | None = None):
    return store.list_applications(status)


@app.get("/api/approvals")
def pending_approvals():
    return store.list_applications("awaiting_%")


@app.get("/api/applications/{thread_id}")
def get_application(thread_id: str):
    app_row = store.get_application(thread_id)
    if not app_row:
        raise HTTPException(404, "Application not found")
    snapshot = get_graph().get_state(_config(thread_id))
    return {
        **app_row,
        "state": snapshot.values,
        "pending": snapshot.interrupts[0].value if snapshot.interrupts else None,
        "next_nodes": list(snapshot.next),
    }


@app.post("/api/applications/{thread_id}/decision", status_code=202)
def decide(thread_id: str, decision: Decision, background: BackgroundTasks):
    app_row = store.get_application(thread_id)
    if not app_row:
        raise HTTPException(404, "Application not found")
    if not app_row["status"].startswith("awaiting_"):
        raise HTTPException(409, f"Nothing to approve (status: {app_row['status']})")
    store.update_application(thread_id, status="processing")
    background.add_task(
        _run, thread_id, Command(resume=decision.model_dump(exclude_none=True)), app_row["candidate_name"]
    )
    return {"thread_id": thread_id, "status": "processing"}


@app.get("/api/outbox")
def outbox():
    return store.list_outbox()


# Serve the built React dashboard (single service deploy on Render).
if FRONTEND_DIST.exists():
    app.mount("/assets", StaticFiles(directory=FRONTEND_DIST / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str):
        file = (FRONTEND_DIST / path).resolve()
        if path and file.is_file() and file.is_relative_to(FRONTEND_DIST):
            return FileResponse(file)
        return FileResponse(FRONTEND_DIST / "index.html")
