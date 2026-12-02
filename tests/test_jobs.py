"""Jobs tab API: add / edit / close / reopen jobs and keep pgvector in sync.

Uses the real local embedding model and the test database; no LLM calls.
"""

import uuid

import pytest
from fastapi.testclient import TestClient

from hiremate import api, store
from hiremate.rag import jobs_by_id, retrieve_jobs, seed_job_rows


TEST_TITLE = "Quantum Chemistry Simulation Engineer"


def _close_test_jobs(client: TestClient) -> None:
    for job in client.get("/api/jobs").json():
        if job["title"].startswith(TEST_TITLE):
            client.post(f"/api/jobs/{job['id']}/close")


@pytest.fixture(scope="module")
def http():
    store.init_db()
    seed_job_rows()
    client = TestClient(api.app)
    _close_test_jobs(client)  # leftovers from an interrupted run would skew search results
    yield client
    _close_test_jobs(client)


def new_job(**overrides) -> dict:
    # A unique, unusual role so vector search can only match this job.
    tag = uuid.uuid4().hex[:6]
    job = {
        "title": f"{TEST_TITLE} {tag}",
        "department": "Research",
        "location": "Remote",
        "seniority": "Senior",
        "min_years": 4,
        "required_skills": ["Quantum chemistry", "DFT simulations", " Gaussian ", "quantum chemistry", ""],
        "nice_to_have": ["Qiskit"],
        "description": "Run density functional theory simulations of molecules for drug discovery.",
    }
    return job | overrides


def top_ids(query: str) -> list[str]:
    return [doc.metadata["job_id"] for doc, _ in retrieve_jobs(query, k=3)]


def test_create_job_is_saved_cleaned_and_searchable(http):
    res = http.post("/api/jobs", json=new_job())
    assert res.status_code == 201, res.text
    job = res.json()
    assert job["id"].startswith("JOB-") and job["status"] == "open"
    # skills are trimmed and de-duplicated (case-insensitive), blanks dropped
    assert job["required_skills"] == ["Quantum chemistry", "DFT simulations", "Gaussian"]
    assert job["id"] in jobs_by_id()
    assert top_ids("DFT quantum chemistry simulations of molecules")[0] == job["id"]


def test_edit_job_updates_requirements(http):
    job = http.post("/api/jobs", json=new_job()).json()
    res = http.put(f"/api/jobs/{job['id']}", json=new_job(title=job["title"], required_skills=["Quantum chemistry", "Rust"]))
    assert res.status_code == 200, res.text
    assert res.json()["required_skills"] == ["Quantum chemistry", "Rust"]
    assert store.get_job(job["id"])["required_skills"] == ["Quantum chemistry", "Rust"]


def test_close_removes_job_from_matching_and_reopen_restores_it(http):
    job = http.post("/api/jobs", json=new_job()).json()
    query = "DFT quantum chemistry simulations of molecules"

    assert http.post(f"/api/jobs/{job['id']}/close").json()["status"] == "closed"
    assert job["id"] not in jobs_by_id()
    assert job["id"] not in top_ids(query)
    open_ids = [j["id"] for j in http.get("/api/jobs").json()]
    all_ids = [j["id"] for j in http.get("/api/jobs?include_closed=true").json()]
    assert job["id"] not in open_ids and job["id"] in all_ids

    assert http.post(f"/api/jobs/{job['id']}/reopen").json()["status"] == "open"
    assert job["id"] in top_ids(query)


@pytest.mark.parametrize(
    "overrides",
    [
        {"required_skills": []},
        {"required_skills": ["  ", ""]},  # only blanks -> nothing left
        {"seniority": "Wizard"},
        {"min_years": -1},
        {"description": "too short"},
    ],
)
def test_invalid_job_is_rejected(http, overrides):
    assert http.post("/api/jobs", json=new_job(**overrides)).status_code == 422


def test_unknown_job_404(http):
    assert http.post("/api/jobs/JOB-999/close").status_code == 404
