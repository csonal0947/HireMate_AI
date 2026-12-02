"""Shared Postgres connection pool + app tables (applications index and email outbox).

The LangGraph checkpoint tables (managed by PostgresSaver) hold the real workflow state;
`applications` is just a lightweight index so the dashboard can list threads quickly.
"""

from functools import lru_cache

from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from hiremate import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS applications (
    thread_id       TEXT PRIMARY KEY,
    candidate_name  TEXT NOT NULL,
    candidate_email TEXT NOT NULL,
    status          TEXT NOT NULL,
    job_id          TEXT,
    job_title       TEXT,
    match_score     INT,
    error           TEXT,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS email_outbox (
    id         SERIAL PRIMARY KEY,
    thread_id  TEXT,
    to_email   TEXT NOT NULL,
    subject    TEXT NOT NULL,
    body       TEXT NOT NULL,
    kind       TEXT,
    sent_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);
"""


@lru_cache(maxsize=1)
def get_pool() -> ConnectionPool:
    pool = ConnectionPool(
        conninfo=config.psycopg_url(),
        max_size=10,
        # These kwargs are required by langgraph's PostgresSaver.
        kwargs={"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row},
        open=True,
    )
    return pool


def init_db() -> None:
    with get_pool().connection() as conn:
        conn.execute("CREATE EXTENSION IF NOT EXISTS vector")
        for statement in SCHEMA.split(";"):
            if statement.strip():
                conn.execute(statement)


def create_application(thread_id: str, name: str, email: str) -> None:
    with get_pool().connection() as conn:
        conn.execute(
            "INSERT INTO applications (thread_id, candidate_name, candidate_email, status) "
            "VALUES (%s, %s, %s, 'processing')",
            (thread_id, name, email),
        )


def update_application(thread_id: str, **fields) -> None:
    if not fields:
        return
    cols = ", ".join(f"{key} = %s" for key in fields)
    with get_pool().connection() as conn:
        conn.execute(
            f"UPDATE applications SET {cols}, updated_at = now() WHERE thread_id = %s",
            (*fields.values(), thread_id),
        )


def list_applications(status: str | None = None) -> list[dict]:
    query = "SELECT * FROM applications"
    params: tuple = ()
    if status:
        query += " WHERE status LIKE %s"
        params = (status,)
    with get_pool().connection() as conn:
        return conn.execute(query + " ORDER BY created_at DESC", params).fetchall()


def get_application(thread_id: str) -> dict | None:
    with get_pool().connection() as conn:
        return conn.execute(
            "SELECT * FROM applications WHERE thread_id = %s", (thread_id,)
        ).fetchone()


def save_email(thread_id: str, to_email: str, subject: str, body: str, kind: str) -> int:
    with get_pool().connection() as conn:
        row = conn.execute(
            "INSERT INTO email_outbox (thread_id, to_email, subject, body, kind) "
            "VALUES (%s, %s, %s, %s, %s) RETURNING id",
            (thread_id, to_email, subject, body, kind),
        ).fetchone()
    return row["id"]


def list_outbox() -> list[dict]:
    with get_pool().connection() as conn:
        return conn.execute("SELECT * FROM email_outbox ORDER BY sent_at DESC").fetchall()
