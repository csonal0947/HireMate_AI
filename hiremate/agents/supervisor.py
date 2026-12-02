"""Supervisor agent: decides which worker runs next.

The workflow rules (`allowed_next`) define which steps are *legal* given the current state.
In "llm" mode the supervisor LLM chooses among the legal steps (e.g. whether an unqualified
candidate still goes to the matcher or straight to a rejection email) and explains why; an
illegal or failed choice falls back to the rule-based default. In "rules" mode no LLM is used.
"""

import logging
from typing import Literal

from langchain_core.prompts import ChatPromptTemplate
from pydantic import BaseModel, Field

from hiremate import config
from hiremate.llm import get_supervisor_llm, structured
from hiremate.state import HireState

log = logging.getLogger(__name__)

Step = Literal[
    "screener", "matcher", "shortlist_review", "email_writer", "send_review", "send_email", "FINISH"
]


def allowed_next(state: HireState) -> list[str]:
    """Legal next steps; the first item is the rule-based default."""
    screening = state.get("screening")
    if not screening:
        return ["screener"]
    if not state.get("shortlist_decision"):
        if not state.get("match"):
            # An unqualified candidate may skip matching and get a rejection draft directly.
            return ["matcher"] if screening.get("qualified") else ["email_writer", "matcher"]
        return ["shortlist_review"]
    if not state.get("email"):
        return ["email_writer"]
    if not state.get("email_decision"):
        return ["send_review"]
    if state["email_decision"] == "approved" and not state.get("email_sent"):
        return ["send_email"]
    return ["FINISH"]


class Route(BaseModel):
    next: Step = Field(description="The next worker to run")
    reason: str = Field(description="One short sentence explaining the choice")


PROMPT = ChatPromptTemplate.from_messages(
    [
        (
            "system",
            "You are the supervisor of a recruiting team with these workers:\n"
            "- screener: extracts a structured report from the resume\n"
            "- matcher: finds the best open job using vector search tools\n"
            "- shortlist_review: a HUMAN approves/edits/rejects the shortlist\n"
            "- email_writer: drafts an interview invite or rejection email\n"
            "- send_review: a HUMAN approves/edits/rejects the email before sending\n"
            "- send_email: sends the approved email\n"
            "- FINISH: the workflow is done\n"
            "Pick the next worker. You MUST choose one of the allowed options. If a candidate is "
            "not qualified, skip matching and go to email_writer for a polite rejection.",
        ),
        ("human", "Current state:\n{progress}\n\nAllowed options: {options}"),
    ]
)


def _progress(state: HireState) -> str:
    screening = state.get("screening") or {}
    match = state.get("match") or {}
    lines = [
        f"screening: {'done' if screening else 'missing'}"
        + (f" (qualified={screening.get('qualified')}, {screening.get('reason')})" if screening else ""),
        f"match: {match.get('job_id', 'missing')}"
        + (f" score={match.get('match_score')}" if match else ""),
        f"shortlist_decision: {state.get('shortlist_decision', 'pending')}",
        f"email: {(state.get('email') or {}).get('kind', 'not drafted')}",
        f"email_decision: {state.get('email_decision', 'pending')}",
        f"email_sent: {state.get('email_sent', False)}",
    ]
    return "\n".join(lines)


def supervisor_agent(state: HireState) -> dict:
    options = allowed_next(state)
    choice, reason = options[0], "workflow rule"
    if config.SUPERVISOR_MODE == "llm" and len(options) > 1:
        try:
            chain = (PROMPT | structured(get_supervisor_llm(), Route)).with_config(
                run_name="supervisor_agent"
            )
            route: Route = chain.invoke({"progress": _progress(state), "options": options})
            if route.next in options:
                choice, reason = route.next, route.reason
            else:
                reason = f"LLM chose illegal step '{route.next}', used rule default"
        except Exception as exc:  # noqa: BLE001
            log.warning("Supervisor LLM failed (%s); using rule default", exc)
            reason = "LLM unavailable, used rule default"

    update: dict = {"next": choice, "history": [{"agent": "supervisor", "summary": f"-> {choice}: {reason}"}]}
    if choice == "email_writer" and not state.get("shortlist_decision"):
        update["shortlist_decision"] = "auto_rejected"
    if choice == "FINISH":
        update["status"] = "completed" if state.get("email_sent") else "closed_without_email"
    return update
