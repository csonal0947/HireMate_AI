"""Offline tests of graph wiring, human-in-the-loop interrupts and Postgres checkpointing.

LLM-backed agents are replaced with fakes, so only a running Postgres is needed:
    docker compose up -d db && pytest -q
"""

import uuid

import pytest
from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.types import Command

import hiremate.graph as g
from hiremate import config, store
from hiremate.agents.supervisor import allowed_next
from hiremate.rag import seed_job_rows


@pytest.fixture(autouse=True)
def fake_agents(monkeypatch):
    monkeypatch.setattr(config, "SUPERVISOR_MODE", "rules")
    monkeypatch.setattr(
        g,
        "screener_agent",
        lambda s: {
            "screening": {"qualified": "junk" not in s["resume"], "skills": ["Python"], "primary_role": "Eng",
                          "years_experience": 5, "reason": "fake"},
            "history": [{"agent": "screener", "summary": "fake"}],
        },
    )
    monkeypatch.setattr(
        g,
        "matcher_agent",
        lambda s: {
            "match": {"job_id": "JOB-001", "job_title": "Senior Backend Engineer (Python)", "match_score": 90,
                      "matched_skills": ["Python"]},
            "history": [{"agent": "matcher", "summary": "fake"}],
        },
    )
    monkeypatch.setattr(
        g,
        "email_writer_agent",
        lambda s: {
            "email": {"kind": "interview_invite" if s["shortlist_decision"] == "approved" else "rejection",
                      "subject": "Hello", "body": "Body"},
            "history": [{"agent": "email_writer", "summary": "fake"}],
        },
    )
    store.init_db()
    seed_job_rows()  # the shortlist 'edit' test picks JOB-004 from the jobs table


def _new_graph():
    saver = PostgresSaver(store.get_pool())
    saver.setup()
    return g.build_graph(saver)


def _start(graph, resume="Python dev"):
    thread_id = str(uuid.uuid4())
    cfg = {"configurable": {"thread_id": thread_id}}
    graph.invoke({"candidate_name": "Test", "candidate_email": "t@example.com", "resume": resume, "history": []}, cfg)
    return cfg


def test_full_flow_with_edits_survives_restart():
    cfg = _start(_new_graph())
    snap = _new_graph().get_state(cfg)
    assert snap.interrupts[0].value["step"] == "shortlist"

    # A brand-new graph instance (like a server restart) resumes from the Postgres checkpoint.
    graph = _new_graph()
    graph.invoke(Command(resume={"action": "edit", "job_id": "JOB-004"}), cfg)
    snap = graph.get_state(cfg)
    assert snap.interrupts[0].value["step"] == "send_email"
    assert snap.values["match"]["job_id"] == "JOB-004"
    assert snap.values["email"]["kind"] == "interview_invite"

    graph.invoke(Command(resume={"action": "edit", "subject": "Edited subject"}), cfg)
    snap = graph.get_state(cfg)
    assert snap.next == ()
    assert snap.values["email_sent"] is True
    assert snap.values["status"] == "completed"
    assert store.list_outbox()[0]["subject"] == "Edited subject"


def test_reject_shortlist_then_discard_email():
    graph = _new_graph()
    cfg = _start(graph)
    graph.invoke(Command(resume={"action": "reject", "note": "not now"}), cfg)
    snap = graph.get_state(cfg)
    assert snap.values["email"]["kind"] == "rejection"
    graph.invoke(Command(resume={"action": "reject"}), cfg)
    snap = graph.get_state(cfg)
    assert snap.values["status"] == "closed_without_email"
    assert not snap.values.get("email_sent")


def test_unqualified_candidate_skips_matcher():
    graph = _new_graph()
    cfg = _start(graph, resume="junk resume")
    snap = graph.get_state(cfg)
    assert snap.interrupts[0].value["step"] == "send_email"  # no shortlist gate
    assert "match" not in snap.values
    assert snap.values["shortlist_decision"] == "auto_rejected"


def test_allowed_next_rules():
    assert allowed_next({}) == ["screener"]
    assert allowed_next({"screening": {"qualified": True}}) == ["matcher"]
    assert allowed_next({"screening": {"qualified": False}}) == ["email_writer", "matcher"]
    assert allowed_next({"screening": {"qualified": True}, "match": {"job_id": "x"}}) == ["shortlist_review"]
