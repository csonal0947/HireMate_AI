"""Shared LangGraph state for one candidate application (one thread)."""

import operator
from typing import Annotated, TypedDict


class HireState(TypedDict, total=False):
    # Inputs
    candidate_name: str
    candidate_email: str
    resume: str
    resume_filename: str  # set when the resume was uploaded as a PDF

    # Agent outputs
    screening: dict  # screener agent
    match: dict  # matcher agent
    email: dict  # email writer agent: {kind, subject, body}

    # Human decisions (HITL)
    shortlist_decision: str  # approved | rejected | auto_rejected
    reviewer_note: str
    email_decision: str  # approved | rejected
    email_sent: bool

    # Control
    next: str  # set by the supervisor
    status: str
    history: Annotated[list[dict], operator.add]  # audit trail, appended by every node
