"""Central configuration, read from environment variables (and a local .env file)."""

import os

from dotenv import load_dotenv

load_dotenv()

# Postgres (with the pgvector extension). Render provides DATABASE_URL automatically.
DATABASE_URL = os.getenv(
    "DATABASE_URL", "postgresql://hiremate:hiremate@localhost:5433/hiremate"
)

# Any LangChain `init_chat_model` string works, e.g.
#   anthropic:claude-opus-5-5 | groq:llama-3.3-70b-versatile | openai:gpt-4.1-mini
LLM_MODEL = os.getenv("LLM_MODEL", "anthropic:claude-opus-5-5")
# A smaller/faster model for the supervisor's routing decisions.
SUPERVISOR_MODEL = os.getenv("SUPERVISOR_MODEL", "anthropic:claude-haiku-5-5")
# Claude effort level (low | medium | high | xhigh | max). Ignored by other providers.
LLM_EFFORT = os.getenv("LLM_EFFORT", "low")
# "llm" = the supervisor asks an LLM which agent runs next (guarded by workflow rules).
# "rules" = deterministic routing only (no LLM call, useful for tests / low rate limits).
SUPERVISOR_MODE = os.getenv("SUPERVISOR_MODE", "llm")

# Local embedding model (runs on CPU via FastEmbed / ONNX, no API key needed).
EMBED_MODEL = os.getenv("EMBED_MODEL", "BAAI/bge-small-en-v1.5")
JOBS_COLLECTION = os.getenv("JOBS_COLLECTION", "job_descriptions")

# How many job descriptions the retriever returns to the LLM.
RETRIEVAL_K = int(os.getenv("RETRIEVAL_K", "3"))

LANGSMITH_PROJECT = os.getenv("LANGSMITH_PROJECT", "hiremate-ai")


def _strip_scheme(url: str) -> str:
    for prefix in ("postgresql+psycopg://", "postgresql://", "postgres://"):
        if url.startswith(prefix):
            return url[len(prefix):]
    raise ValueError(f"Unsupported DATABASE_URL scheme: {url.split('://')[0]}")


def psycopg_url() -> str:
    """Plain libpq URL used by psycopg / PostgresSaver."""
    return "postgresql://" + _strip_scheme(DATABASE_URL)


def sqlalchemy_url() -> str:
    """SQLAlchemy URL (psycopg3 driver) used by langchain-postgres PGVector."""
    return "postgresql+psycopg://" + _strip_scheme(DATABASE_URL)
