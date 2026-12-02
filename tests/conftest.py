"""Test setup: stay offline and never touch the app's real database.

Tests run against a separate `<db>_test` database on the same Postgres server (created
automatically), so test emails and checkpoints never show up in the dashboard.
This runs before any `hiremate` import, so `hiremate.config` picks up the test URL.
"""

import os

import psycopg
from dotenv import load_dotenv

load_dotenv()

os.environ["LANGSMITH_TRACING"] = "false"
os.environ["LANGCHAIN_TRACING_V2"] = "false"

_base_url = os.getenv("DATABASE_URL", "postgresql://hiremate:hiremate@localhost:5433/hiremate")
_server_url, _, _db_name = _base_url.rpartition("/")
_test_db = f"{_db_name.split('?')[0]}_test"

with psycopg.connect(_base_url, autocommit=True) as conn:
    if not conn.execute("SELECT 1 FROM pg_database WHERE datname = %s", (_test_db,)).fetchone():
        conn.execute(f'CREATE DATABASE "{_test_db}"')

os.environ["DATABASE_URL"] = f"{_server_url}/{_test_db}"
