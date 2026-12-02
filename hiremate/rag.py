"""LangChain RAG over job descriptions stored in PostgreSQL + pgvector.

`match_chain` is an LCEL chain:  resume -> pgvector retriever (top-k jobs) -> LLM picks the
best job with a structured `JobMatch` output.
"""

import json
from functools import lru_cache
from pathlib import Path

from langchain_core.documents import Document
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.runnables import RunnableLambda, RunnablePassthrough
from langchain_postgres import PGVector
from pydantic import BaseModel, Field

from hiremate import config
from hiremate.llm import get_embeddings, get_llm, structured

JOBS_FILE = Path(__file__).parent / "data" / "jobs.json"


def load_jobs() -> list[dict]:
    return json.loads(JOBS_FILE.read_text())


@lru_cache(maxsize=1)
def jobs_by_id() -> dict[str, dict]:
    return {job["id"]: job for job in load_jobs()}


def job_to_text(job: dict) -> str:
    return (
        f"{job['title']} ({job['seniority']}, {job['min_years']}+ years) - {job['department']}\n"
        f"Required skills: {', '.join(job['required_skills'])}\n"
        f"Nice to have: {', '.join(job['nice_to_have'])}\n"
        f"{job['description']}"
    )


@lru_cache(maxsize=1)
def get_vector_store() -> PGVector:
    return PGVector(
        embeddings=get_embeddings(),
        collection_name=config.JOBS_COLLECTION,
        connection=config.sqlalchemy_url(),
        use_jsonb=True,
    )


def seed_jobs() -> int:
    """Embed every job description and upsert it into pgvector (idempotent)."""
    jobs = load_jobs()
    docs = [
        Document(
            page_content=job_to_text(job),
            metadata={"job_id": job["id"], "title": job["title"], "location": job["location"]},
        )
        for job in jobs
    ]
    get_vector_store().add_documents(docs, ids=[job["id"] for job in jobs])
    return len(docs)


def retrieve_jobs(resume: str, k: int | None = None) -> list[tuple[Document, float]]:
    """Return the top-k (document, cosine distance) pairs for a resume or query."""
    return get_vector_store().similarity_search_with_score(resume, k=k or config.RETRIEVAL_K)


# --------------------------------------------------------------------------------------
# Matching chain
# --------------------------------------------------------------------------------------
class JobMatch(BaseModel):
    """The single best job for a candidate."""

    job_id: str = Field(description="ID of the best matching job, e.g. JOB-004")
    job_title: str = Field(description="Title of the best matching job")
    match_score: int = Field(ge=0, le=100, description="How well the candidate fits (0-100)")
    matched_skills: list[str] = Field(description="Required skills the candidate clearly has")
    missing_skills: list[str] = Field(description="Required skills the candidate lacks")
    reasoning: str = Field(description="2-3 sentences explaining the choice")


MATCH_PROMPT = ChatPromptTemplate.from_messages(
    [
        (
            "system",
            "You are an expert technical recruiter. Choose the ONE job from the candidate "
            "jobs below that best fits the resume. Judge by the candidate's primary role and "
            "strongest, most recent skills - not by a single keyword. Only answer with a job_id "
            "that appears in the list. Score 80-100 = strong fit, 50-79 = partial fit, "
            "below 50 = weak fit.\n\nCandidate jobs:\n{jobs}",
        ),
        ("human", "Resume:\n{resume}"),
    ]
)


def _format_jobs(resume: str) -> str:
    hits = retrieve_jobs(resume)
    return "\n\n".join(f"[{doc.metadata['job_id']}] {doc.page_content}" for doc, _ in hits)


def build_match_chain():
    return (
        {"jobs": RunnableLambda(_format_jobs), "resume": RunnablePassthrough()}
        | MATCH_PROMPT
        | structured(get_llm(), JobMatch)
    ).with_config(run_name="job_match_chain")


@lru_cache(maxsize=1)
def match_chain():
    return build_match_chain()


def match_resume(resume: str) -> JobMatch:
    return match_chain().invoke(resume)
