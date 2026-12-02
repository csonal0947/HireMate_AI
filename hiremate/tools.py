"""Tools exposed to the agents via LLM tool calling."""

from langchain_core.tools import tool

from hiremate import store
from hiremate.rag import job_to_text, jobs_by_id, retrieve_jobs


@tool
def search_jobs(query: str) -> str:
    """Semantic search over open job descriptions (pgvector).

    Pass a short description of the candidate's profile, e.g.
    "5 years Python FastAPI PostgreSQL backend engineer". Returns the top matching jobs
    with their IDs, required skills and a similarity score (higher is better).
    """
    hits = retrieve_jobs(query)
    return "\n\n".join(
        f"[{doc.metadata['job_id']}] similarity={1 - distance:.2f}\n{doc.page_content}"
        for doc, distance in hits
    )


@tool
def get_job_details(job_id: str) -> str:
    """Get the full job description for a job ID such as JOB-003."""
    job = jobs_by_id().get(job_id.strip().upper())
    if not job:
        return f"No job with id {job_id}. Valid ids: {', '.join(jobs_by_id())}"
    return f"[{job['id']}] {job_to_text(job)}\nLocation: {job['location']}"


@tool
def send_email(thread_id: str, to_email: str, subject: str, body: str, kind: str) -> str:
    """Send an email to a candidate.

    Demo implementation: the email is written to the `email_outbox` table instead of a
    real mail server. Only called after a human approved the draft.
    """
    email_id = store.save_email(thread_id, to_email, subject, body, kind)
    return f"Email #{email_id} sent to {to_email}"
