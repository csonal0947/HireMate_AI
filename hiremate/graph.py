"""The HireMate LangGraph: supervisor + 3 worker agents + 2 human-in-the-loop gates.

    START -> supervisor -> {screener | matcher | email_writer | shortlist_review |
                            send_review | send_email} -> supervisor -> ... -> END

`shortlist_review` and `send_review` call `interrupt()`; the graph pauses, the state is saved
by PostgresSaver, and it resumes later with `Command(resume={"action": ...})`.
"""

from functools import lru_cache

from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from hiremate import store
from hiremate.agents.email_writer import email_writer_agent
from hiremate.agents.matcher import matcher_agent
from hiremate.agents.screener import screener_agent
from hiremate.agents.supervisor import supervisor_agent
from hiremate.rag import jobs_by_id
from hiremate.state import HireState
from hiremate.tools import send_email


# --------------------------------------------------------------------------------------
# Human-in-the-loop gates. Code before interrupt() re-runs on resume, so keep it pure.
# --------------------------------------------------------------------------------------
def shortlist_review(state: HireState) -> dict:
    match = state["match"]
    decision = interrupt(
        {
            "step": "shortlist",
            "question": f"Shortlist {state['candidate_name']} for {match['job_title']}?",
            "screening": state["screening"],
            "match": match,
            "actions": ["approve", "edit", "reject"],
        }
    )
    action = decision.get("action")
    note = decision.get("note") or ""
    if action == "reject":
        return {
            "shortlist_decision": "rejected",
            "reviewer_note": note,
            "status": "shortlist_rejected",
            "history": [{"agent": "human", "summary": f"Rejected shortlist. {note}".strip()}],
        }
    update: dict = {"shortlist_decision": "approved", "reviewer_note": note, "status": "shortlisted"}
    summary = f"Approved shortlist for {match['job_id']}"
    if action == "edit":
        new_job = jobs_by_id().get(decision.get("job_id") or match["job_id"])
        if new_job is None:
            raise ValueError(f"Unknown job_id {decision.get('job_id')}")
        update["match"] = match | {
            "job_id": new_job["id"],
            "job_title": new_job["title"],
            "match_score": int(decision.get("match_score") or match["match_score"]),
            "edited_by_human": True,
        }
        summary = f"Edited shortlist -> {new_job['id']} {new_job['title']}"
    update["history"] = [{"agent": "human", "summary": f"{summary}. {note}".strip()}]
    return update


def send_review(state: HireState) -> dict:
    email = state["email"]
    decision = interrupt(
        {
            "step": "send_email",
            "question": f"Send this {email['kind'].replace('_', ' ')} to {state['candidate_email']}?",
            "to": state["candidate_email"],
            "email": email,
            "actions": ["approve", "edit", "reject"],
        }
    )
    action = decision.get("action")
    if action == "reject":
        return {
            "email_decision": "rejected",
            "status": "email_discarded",
            "history": [{"agent": "human", "summary": "Rejected the email draft (not sent)"}],
        }
    update: dict = {"email_decision": "approved"}
    if action == "edit":
        update["email"] = email | {
            "subject": decision.get("subject") or email["subject"],
            "body": decision.get("body") or email["body"],
            "edited_by_human": True,
        }
    update["history"] = [{"agent": "human", "summary": f"{'Edited and approved' if action == 'edit' else 'Approved'} email"}]
    return update


def send_email_node(state: HireState, config) -> dict:
    email = state["email"]
    result = send_email.invoke(
        {
            "thread_id": config["configurable"]["thread_id"],
            "to_email": state["candidate_email"],
            "subject": email["subject"],
            "body": email["body"],
            "kind": email["kind"],
        }
    )
    return {"email_sent": True, "status": "email_sent", "history": [{"agent": "send_email", "summary": result}]}


def route(state: HireState) -> str:
    return END if state["next"] == "FINISH" else state["next"]


def build_graph(checkpointer=None):
    builder = StateGraph(HireState)
    builder.add_node("supervisor", supervisor_agent)
    builder.add_node("screener", screener_agent)
    builder.add_node("matcher", matcher_agent)
    builder.add_node("shortlist_review", shortlist_review)
    builder.add_node("email_writer", email_writer_agent)
    builder.add_node("send_review", send_review)
    builder.add_node("send_email", send_email_node)

    builder.add_edge(START, "supervisor")
    builder.add_conditional_edges(
        "supervisor",
        route,
        ["screener", "matcher", "shortlist_review", "email_writer", "send_review", "send_email", END],
    )
    for worker in ["screener", "matcher", "shortlist_review", "email_writer", "send_review", "send_email"]:
        builder.add_edge(worker, "supervisor")
    return builder.compile(checkpointer=checkpointer, name="hiremate_workflow")


@lru_cache(maxsize=1)
def get_graph():
    """Graph backed by PostgresSaver so paused workflows survive restarts."""
    checkpointer = PostgresSaver(store.get_pool())
    checkpointer.setup()
    return build_graph(checkpointer)
