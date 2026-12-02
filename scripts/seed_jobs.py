"""Embed the 10 job descriptions and store them in Postgres/pgvector.

    python -m scripts.seed_jobs
"""

from hiremate import store
from hiremate.rag import retrieve_jobs, seed_jobs

if __name__ == "__main__":
    store.init_db()
    print(f"Seeded {seed_jobs()} job descriptions.")
    for doc, distance in retrieve_jobs("Python developer with LangChain and RAG experience"):
        print(f"  {doc.metadata['job_id']}  {doc.metadata['title']:<40} similarity={1 - distance:.3f}")
