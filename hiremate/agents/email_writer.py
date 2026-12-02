"""Email writer agent: drafts an interview invitation or a polite rejection."""

from langchain_core.prompts import ChatPromptTemplate
from pydantic import BaseModel, Field

from hiremate.llm import get_llm, structured
from hiremate.state import HireState


class EmailDraft(BaseModel):
    subject: str = Field(description="Email subject line")
    body: str = Field(description="Plain-text email body, signed by 'The HireMate Talent Team'")


PROMPT = ChatPromptTemplate.from_messages(
    [
        (
            "system",
            "You write warm, concise, professional recruiting emails (under 170 words). "
            "Never promise an offer. For invitations, mention the role and 1-2 specific strengths "
            "from the resume and ask the candidate to reply with their availability for a 45-minute "
            "interview next week. For rejections, be kind and encouraging, do not list "
            "weaknesses in detail, and invite them to apply for future roles.",
        ),
        (
            "human",
            "Email type: {kind}\nCandidate: {name}\nRole: {role}\n"
            "Candidate strengths: {strengths}\nRecruiter note (optional): {note}",
        ),
    ]
)


def email_writer_agent(state: HireState) -> dict:
    kind = "interview_invite" if state.get("shortlist_decision") == "approved" else "rejection"
    match = state.get("match") or {}
    screening = state.get("screening") or {}
    chain = (PROMPT | structured(get_llm(temperature=0.3), EmailDraft)).with_config(
        run_name="email_writer_agent"
    )
    draft: EmailDraft = chain.invoke(
        {
            "kind": kind,
            "name": state["candidate_name"],
            "role": match.get("job_title", "the role you applied for"),
            "strengths": ", ".join(match.get("matched_skills") or screening.get("skills", [])[:5]),
            "note": state.get("reviewer_note") or "none",
        }
    )
    return {
        "email": {"kind": kind, **draft.model_dump()},
        "status": "email_drafted",
        "history": [{"agent": "email_writer", "summary": f"Drafted {kind}: {draft.subject}"}],
    }
