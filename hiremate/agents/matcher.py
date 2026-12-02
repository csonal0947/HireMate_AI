"""Matcher agent: a tool-calling agent that searches the pgvector job index and picks the
single best job. Falls back to the plain RAG chain if the agent output is invalid."""

import logging
from functools import lru_cache

from langchain.agents import create_agent
from langchain.agents.structured_output import ProviderStrategy, ToolStrategy

from hiremate import config
from hiremate.llm import get_llm, is_anthropic
from hiremate.rag import JobMatch, jobs_by_id, match_resume
from hiremate.state import HireState
from hiremate.tools import get_job_details, search_jobs

log = logging.getLogger(__name__)

SYSTEM_PROMPT = """You are the Matcher agent of an AI recruiting team.
Goal: find the ONE open job that best fits the candidate.

How to work:
1. Call `search_jobs` with a concise description of the candidate's primary role and core skills.
2. If two jobs look close, call `get_job_details` or search again with a different angle.
3. Pick the job that matches the candidate's primary role and strongest recent skills.
   Never pick a job id you have not seen in a tool result.
4. Return your final answer using the JobMatch format.
Scores: 80-100 strong fit, 50-79 partial fit, below 50 weak fit."""


@lru_cache(maxsize=1)
def get_matcher_agent():
    return create_agent(
        get_llm(),
        tools=[search_jobs, get_job_details],
        system_prompt=SYSTEM_PROMPT,
        # Claude Opus 5.5 rejects forced tool calls (which ToolStrategy uses), so use the
        # provider's native structured output for Anthropic models.
        response_format=ProviderStrategy(JobMatch)
        if is_anthropic(config.LLM_MODEL)
        else ToolStrategy(JobMatch),
        name="matcher_agent",
    )


def find_best_job(resume: str, screening: dict | None = None) -> tuple[JobMatch, str]:
    """Run the tool-calling matcher; return (match, method)."""
    profile = ""
    if screening:
        profile = (
            f"Screening summary: {screening['primary_role']}, "
            f"{screening['years_experience']:g} years. Skills: {', '.join(screening['skills'])}\n\n"
        )
    try:
        result = get_matcher_agent().invoke(
            {"messages": [{"role": "user", "content": f"{profile}Resume:\n{resume}"}]},
            {"recursion_limit": 12},
        )
        match: JobMatch | None = result.get("structured_response")
        if match and match.job_id in jobs_by_id():
            # Use the canonical title; the model sometimes copies extra text from tool output.
            match.job_title = jobs_by_id()[match.job_id]["title"]
            return match, "tool_calling_agent"
        log.warning("Matcher agent returned invalid job id; falling back to RAG chain")
    except Exception as exc:  # noqa: BLE001 - any agent failure falls back to the chain
        log.warning("Matcher agent failed (%s); falling back to RAG chain", exc)
    return match_resume(resume), "rag_chain_fallback"


def matcher_agent(state: HireState) -> dict:
    match, method = find_best_job(state["resume"], state.get("screening"))
    data = match.model_dump() | {"method": method}
    return {
        "match": data,
        "status": "matched",
        "history": [
            {
                "agent": "matcher",
                "summary": f"{match.job_id} {match.job_title} (score {match.match_score}) via {method}",
            }
        ],
    }
