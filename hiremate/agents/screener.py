"""Screener agent: reads the raw resume and extracts a structured screening report."""

from langchain_core.prompts import ChatPromptTemplate
from pydantic import BaseModel, Field

from hiremate.llm import get_llm, structured
from hiremate.state import HireState


class Screening(BaseModel):
    candidate_name: str = Field(description="Full name from the resume")
    primary_role: str = Field(description="The candidate's main professional role, e.g. 'Data Engineer'")
    years_experience: float = Field(description="Total years of professional experience")
    skills: list[str] = Field(description="Key technical / professional skills (max 15)")
    education: str = Field(description="Highest relevant degree, or 'Not stated'")
    summary: str = Field(description="2-sentence neutral summary of the candidate")
    red_flags: list[str] = Field(
        default_factory=list,
        description="Concrete concerns only, e.g. 'no professional experience', 'resume is mostly empty'",
    )
    qualified: bool = Field(
        description="True if the resume shows real professional experience in a tech, data or "
        "design role and is worth matching to jobs; False for empty, irrelevant or junk resumes"
    )
    reason: str = Field(description="One sentence explaining the qualified decision")


PROMPT = ChatPromptTemplate.from_messages(
    [
        (
            "system",
            "You are a fair, careful resume screener for a tech company. Extract facts from the "
            "resume only - never invent experience. Ignore name, gender, age, nationality and other "
            "protected attributes when deciding `qualified`.",
        ),
        ("human", "Candidate: {name}\n\nResume:\n{resume}"),
    ]
)


def screener_agent(state: HireState) -> dict:
    chain = (PROMPT | structured(get_llm(), Screening)).with_config(
        run_name="screener_agent"
    )
    result: Screening = chain.invoke(
        {"name": state["candidate_name"], "resume": state["resume"]}
    )
    return {
        "screening": result.model_dump(),
        "status": "screened",
        "history": [
            {
                "agent": "screener",
                "summary": f"{result.primary_role}, {result.years_experience:g} yrs - "
                f"{'qualified' if result.qualified else 'not qualified'}: {result.reason}",
            }
        ],
    }
