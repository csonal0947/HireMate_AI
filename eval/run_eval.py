"""Evaluate resume -> job matching with LangSmith.

    python -m eval.run_eval                 # evaluates the RAG chain (default)
    python -m eval.run_eval --target agent  # evaluates the tool-calling matcher agent

Creates (or reuses) the LangSmith dataset `hiremate-resume-matching` from eval/resumes.json,
runs an experiment and prints the scores. Requires LANGSMITH_API_KEY and an LLM key.
"""

import argparse
import json
from pathlib import Path

from langsmith import Client

from hiremate import config
from hiremate.agents.matcher import find_best_job
from hiremate.rag import match_resume, retrieve_jobs, seed_jobs

DATASET_NAME = "hiremate-resume-matching"
RESUMES = Path(__file__).parent / "resumes.json"
RESULTS = Path(__file__).parent / "results"


def ensure_dataset(client: Client) -> str:
    rows = json.loads(RESUMES.read_text())
    if client.has_dataset(dataset_name=DATASET_NAME):
        dataset = client.read_dataset(dataset_name=DATASET_NAME)
        existing = {ex.metadata.get("resume_id") for ex in client.list_examples(dataset_id=dataset.id)}
    else:
        dataset = client.create_dataset(
            DATASET_NAME, description="20 labelled resumes -> correct job id (HireMate AI)"
        )
        existing = set()
    new = [r for r in rows if r["id"] not in existing]
    if new:
        client.create_examples(
            dataset_id=dataset.id,
            examples=[
                {
                    "inputs": {"resume": r["resume"]},
                    "outputs": {"job_id": r["expected_job_id"]},
                    "metadata": {"resume_id": r["id"], "difficulty": r["difficulty"]},
                }
                for r in new
            ],
        )
    return DATASET_NAME


# ---- targets ------------------------------------------------------------------------
def chain_target(inputs: dict) -> dict:
    match = match_resume(inputs["resume"])
    retrieved = [doc.metadata["job_id"] for doc, _ in retrieve_jobs(inputs["resume"])]
    return {"job_id": match.job_id, "match_score": match.match_score, "retrieved": retrieved}


def agent_target(inputs: dict) -> dict:
    match, method = find_best_job(inputs["resume"])
    retrieved = [doc.metadata["job_id"] for doc, _ in retrieve_jobs(inputs["resume"])]
    return {"job_id": match.job_id, "match_score": match.match_score, "retrieved": retrieved, "method": method}


# ---- evaluators ---------------------------------------------------------------------
def match_accuracy(outputs: dict, reference_outputs: dict) -> dict:
    """1 if the chosen job is the labelled correct job."""
    return {"key": "match_accuracy", "score": int(outputs["job_id"] == reference_outputs["job_id"])}


def retrieval_recall_at_k(outputs: dict, reference_outputs: dict) -> dict:
    """1 if pgvector returned the correct job anywhere in the top-k candidates."""
    return {"key": f"recall_at_{config.RETRIEVAL_K}", "score": int(reference_outputs["job_id"] in outputs["retrieved"])}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--target", choices=["chain", "agent"], default="chain")
    parser.add_argument("--concurrency", type=int, default=2)
    args = parser.parse_args()

    seed_jobs()
    client = Client()
    dataset = ensure_dataset(client)
    target = chain_target if args.target == "chain" else agent_target

    results = client.evaluate(
        target,
        data=dataset,
        evaluators=[match_accuracy, retrieval_recall_at_k],
        experiment_prefix=f"hiremate-{args.target}",
        metadata={"llm": config.LLM_MODEL, "embeddings": config.EMBED_MODEL, "k": config.RETRIEVAL_K},
        max_concurrency=args.concurrency,
    )

    rows = list(results)
    scores: dict[str, list[int]] = {}
    for row in rows:
        for res in row["evaluation_results"]["results"]:
            scores.setdefault(res.key, []).append(res.score or 0)
    summary = {
        "experiment": results.experiment_name,
        "target": args.target,
        "llm": config.LLM_MODEL,
        "n_examples": len(rows),
        **{key: round(sum(vals) / len(vals), 3) for key, vals in scores.items()},
    }
    misses = [
        {"expected": r["example"].outputs["job_id"], "got": (r["run"].outputs or {}).get("job_id")}
        for r in rows
        if (r["run"].outputs or {}).get("job_id") != r["example"].outputs["job_id"]
    ]
    RESULTS.mkdir(exist_ok=True)
    (RESULTS / f"{args.target}_summary.json").write_text(json.dumps(summary | {"misses": misses}, indent=2))
    print(json.dumps(summary | {"misses": misses}, indent=2))


if __name__ == "__main__":
    main()
