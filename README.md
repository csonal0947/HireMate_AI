# 🤝 HireMate AI: Multi-Agent Recruitment Assistant

HireMate AI screens resumes, matches them to open jobs and writes candidate emails. A **human approves every important decision**. It is built with **LangChain, LangGraph, PostgreSQL/pgvector, LangSmith, FastAPI and React**.

**Live demo:** https://hiremate-ai-vtxs.onrender.com (free Render instance: the first load after a quiet period can take up to a minute while it wakes up)

![HireMate AI dashboard: an application matched to the GenAI / LLM Engineer role (score 93) with its interview email sent after human approval](docs/dashboard.png)

| Concept | Where it lives |
|---|---|
| **LangChain RAG** (pgvector) | [`hiremate/rag.py`](hiremate/rag.py): job descriptions embedded in Postgres + an LCEL matching chain |
| **Jobs tab** | recruiters add, edit, close and reopen roles from the dashboard; pgvector is re-indexed instantly |
| **Multi-agent system** | [`hiremate/agents/`](hiremate/agents): screener, matcher, email writer + a supervisor |
| **Tool calling** | [`hiremate/tools.py`](hiremate/tools.py): `search_jobs`, `get_job_details`, `send_email`; the matcher is a tool-calling agent |
| **Human-in-the-loop** | [`hiremate/graph.py`](hiremate/graph.py): `interrupt()` before **shortlist** and before **send email** (Approve / Edit / Reject) |
| **Checkpointing** | `PostgresSaver`: a paused workflow survives restarts and resumes days later |
| **LangSmith** | tracing via env vars + [`eval/run_eval.py`](eval/run_eval.py) on 20 labelled resumes |
| **FastAPI + React** | [`hiremate/api.py`](hiremate/api.py) + [`frontend/`](frontend): dashboard of pending approvals |
| **Deploy** | [`Dockerfile`](Dockerfile) + [`render.yaml`](render.yaml) (Render Blueprint) |

---

## How it works

```mermaid
flowchart LR
    S([START]) --> SUP{Supervisor}
    SUP -->|1| SCR[Screener agent<br/>structured resume report]
    SUP -->|2| MAT[Matcher agent<br/>tool calling + pgvector]
    SUP -->|3| HR1[/⏸ Human: shortlist?<br/>approve · edit · reject/]
    SUP -->|4| EML[Email writer agent<br/>invite or rejection]
    SUP -->|5| HR2[/⏸ Human: send email?<br/>approve · edit · reject/]
    SUP -->|6| SEND[send_email tool]
    SCR & MAT & HR1 & EML & HR2 & SEND --> SUP
    SUP -->|FINISH| E([END])
    PG[(PostgreSQL<br/>pgvector + checkpoints)] -.-> MAT
    PG -.-> HR1
    PG -.-> HR2
```

0. **Upload**: the recruiter uploads the resume as a **PDF** (or pastes text). [`hiremate/pdf.py`](hiremate/pdf.py) extracts the text with `pypdf`, rejecting non-PDFs, password-protected or scanned (image-only) files, and anything over 5 MB / 10 pages.
1. **Screener** extracts role, years of experience, skills, red flags and a `qualified` flag (structured output).
2. **Supervisor** decides who runs next. Workflow rules define which steps are *legal*; an LLM chooses among them and explains why (e.g. an unqualified candidate skips matching and goes straight to a polite rejection). Illegal choices fall back to the rule default.
3. **Matcher** is a LangChain `create_agent` tool-calling agent. It calls `search_jobs` (pgvector similarity search) and `get_job_details`, then returns a `JobMatch` (job, 0-100 score, matched/missing skills, reasoning). If its answer is invalid it falls back to the plain RAG chain.
4. **⏸ Shortlist gate**: `interrupt()` pauses the graph. The state is stored by `PostgresSaver` and the dashboard shows it under *Pending approvals*. The recruiter can **Approve**, **Edit** (pick a different job, add a note) or **Reject**.
5. **Email writer** drafts an interview invitation (approved) or a kind rejection (rejected).
6. **⏸ Send gate**: a second `interrupt()`. The recruiter can approve, edit the subject/body, or reject (nothing is sent).
7. **send_email** tool writes the approved email to the `email_outbox` table (a safe stand-in for SMTP).

Resuming is a single call: `graph.invoke(Command(resume={"action": "approve"}), {"configurable": {"thread_id": ...}})`.

### Managing jobs (Jobs tab)

Open roles live in the `jobs` table in Postgres. [`hiremate/data/jobs.json`](hiremate/data/jobs.json) is only the starting set, copied in on the very first start.

| Action in the Jobs tab | What happens |
|---|---|
| **+ New job** | Saved with the next id (`JOB-011`, ...), embedded and added to pgvector. The matcher can pick it for the next applicant. |
| **Edit** (skills, years, description, ...) | Re-embedded with the new text, so matching uses the new requirements right away. |
| **Close** | Removed from pgvector; the matcher and the shortlist "Edit" dropdown stop offering it. Past applications keep their history. |
| **Reopen** | Embedded and searchable again. |

Required skills decide the match (they become the matched/missing skills on the approval card); nice-to-have skills only raise the score. No redeploy is needed. Re-run the evaluation after big changes to the job list, because its labels refer to the original 10 jobs.

---

## Evaluation (LangSmith)

The dataset [`eval/resumes.json`](eval/resumes.json) has **20 hand-labelled resumes**, two per job. Several are deliberately hard: a data scientist who once built a toy chatbot, an ML engineer moving into LLMs, a network engineer turned security engineer, and a UI engineer with a design background.

```bash
python -m eval.run_eval                 # RAG chain   (experiment prefix: hiremate-chain)
python -m eval.run_eval --target agent  # tool-calling matcher agent
```

The script uploads the dataset to LangSmith as `hiremate-resume-matching`, runs an experiment and scores two metrics:

| Metric | What it measures |
|---|---|
| `match_accuracy` | the chosen job equals the labelled job |
| `recall_at_3` | pgvector returned the correct job among the 3 candidates sent to the LLM |

**Results** (LangSmith, December 2026, `claude-opus-5-5` at effort `low`, `bge-small-en-v1.5` embeddings)

> **Evaluated on 20 labelled test resumes: 100% match accuracy (20/20) for both the RAG chain and the tool-calling matcher agent, with 100% recall@3 from pgvector.**

| Approach | Match accuracy | Median latency | Experiment |
|---|---|---|---|
| Vector search only (top-1, no LLM) | 95% (19/20) | <0.1 s | measured locally |
| RAG chain (top-3 + Claude re-ranks) | **100% (20/20)** | 3.8 s | `hiremate-chain-fdec81a0` |
| Tool-calling matcher agent | **100% (20/20)** | 4.8 s | `hiremate-agent-1b13e68e` |

- The LLM step fixes the one case vector search gets wrong: the UI engineer with a design background, whom embeddings alone rank closest to the Product Designer role.
- All 20 agent runs finished through real tool calls (`search_jobs` / `get_job_details`); the RAG-chain fallback was never needed.
- Caveat: 20 resumes across 10 fairly distinct roles is a small test. A harder set (more overlapping roles, noisy real resumes) is the next step before trusting these numbers in production.

Raw summaries: [`eval/results/`](eval/results).

### LangSmith trace

![LangSmith trace of one HireMate workflow: supervisor, screener agent and tool-calling matcher agent running on Claude Opus 5.5](docs/langsmith-trace.png)

Every workflow is traced end to end: `hiremate_workflow` → `supervisor` → `screener_agent` → `matcher_agent` (model calls + `search_jobs` / `get_job_details` tool calls) → … Each trace is tagged with the `thread_id` and candidate name, so you can find the exact run behind any dashboard entry.

The trace above is the first leg of a real run, up to the shortlist pause: **15.6 s, 5.8K tokens, about $0.035** (screener 6.3 s, matcher agent 9.3 s). The supervisor steps take 0.00 s here because the routing was decided by workflow rules; it only calls the LLM when more than one step is legal.

---

## Run it locally

**Requirements:** Python 3.12, Node 20+, Docker.

```bash
git clone https://github.com/csonal0947/HireMate_AI.git && cd HireMate_AI

# 1. Postgres + pgvector
docker compose up -d db

# 2. Python
python3.12 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env        # add ANTHROPIC_API_KEY and LANGSMITH_API_KEY

# 3. Embed the 10 job descriptions into pgvector
python -m scripts.seed_jobs

# 4. API (also seeds jobs on startup)
uvicorn hiremate.api:app --reload --port 8000

# 5. Dashboard (new terminal), at http://localhost:5173
cd frontend && npm install && npm run dev
```

Or run everything in containers: `docker compose up --build` → http://localhost:8000

**Tests** (offline; agents are faked, so only Postgres is needed). They cover both interrupts, edit/reject paths, the supervisor skip and resuming after a restart:

```bash
pytest -q
```

### Configuration

| Variable | Default | Notes |
|---|---|---|
| `LLM_MODEL` | `anthropic:claude-opus-5-5` | any `init_chat_model` string, e.g. `groq:llama-3.3-70b-versatile`, `openai:gpt-4.1-mini` |
| `SUPERVISOR_MODEL` | `anthropic:claude-haiku-5-5` | cheap, fast routing model |
| `LLM_EFFORT` | `low` | Claude effort level (`low`/`medium`/`high`) |
| `SUPERVISOR_MODE` | `llm` | `rules` = deterministic routing, no LLM call |
| `DATABASE_URL` | local docker DB | Render injects this automatically |
| `LANGSMITH_TRACING` / `LANGSMITH_API_KEY` / `LANGSMITH_PROJECT` | `true` / - / `hiremate-ai` | tracing needs only these |

> Claude note: current Claude models reject `temperature` and *forced* tool calls, so for Anthropic models the code uses native structured outputs (`method="json_schema"`, and `ProviderStrategy` in the agent). See [`hiremate/llm.py`](hiremate/llm.py).

---

## API

| Method | Path | Description |
|---|---|---|
| `POST` | `/api/applications/upload` | multipart form: `candidate_name`, `candidate_email`, `resume_pdf` (text-based PDF, ≤ 5 MB / 10 pages) → extracts the text and starts a workflow |
| `POST` | `/api/applications` | `{candidate_name, candidate_email, resume}` (plain text) → starts a workflow (runs in background) |
| `GET` | `/api/approvals` | workflows paused at a human gate |
| `GET` | `/api/applications` | all applications with status / best match |
| `GET` | `/api/applications/{thread_id}` | full graph state, pending interrupt payload, agent timeline |
| `POST` | `/api/applications/{thread_id}/decision` | `{action: approve\|edit\|reject, job_id?, note?, subject?, body?}` → resumes the graph |
| `GET` | `/api/outbox` | emails sent after approval |
| `GET` | `/api/jobs` | open jobs (`?include_closed=true` for all) |
| `POST` | `/api/jobs` | add a job → embedded into pgvector immediately |
| `PUT` | `/api/jobs/{job_id}` | edit a job → re-embedded |
| `POST` | `/api/jobs/{job_id}/close` · `/reopen` | remove from / return to matching |

Interactive docs: `http://localhost:8000/docs`.

---

## Deploy on Render

1. Push this repo to GitHub (done; live at https://hiremate-ai-vtxs.onrender.com).
2. Render dashboard → **New → Blueprint** → select the repo. `render.yaml` creates a **Postgres database** and a **Docker web service** (the React build is served by FastAPI).
3. Enter `ANTHROPIC_API_KEY` and `LANGSMITH_API_KEY` when prompted.
4. Open the service URL. The jobs are embedded into pgvector on first start.

Render Postgres supports the `vector` extension, and the app runs `CREATE EXTENSION IF NOT EXISTS vector` itself. Free-tier services sleep when idle; the first request after sleeping takes about 30-60 s.

---

## Project structure

```
hiremate/
  config.py          env-driven settings
  llm.py             provider-agnostic chat models + local FastEmbed embeddings
  rag.py             pgvector store, seeding, LCEL match chain
  tools.py           search_jobs / get_job_details / send_email tools
  state.py           LangGraph state (with an append-only audit history)
  agents/            screener, matcher (tool calling), email_writer, supervisor
  graph.py           StateGraph, interrupt() gates, PostgresSaver
  store.py           connection pool, jobs table, applications index, email outbox
  api.py             FastAPI app (+ serves the React build)
  data/jobs.json     starting set of 10 jobs (copied into the jobs table on first start)
eval/                20 labelled resumes + LangSmith evaluation
frontend/            React (Vite) dashboard
tests/               offline workflow tests
scripts/seed_jobs.py embed jobs into pgvector
```

## Responsible use

HireMate is a decision-support tool, not a decision maker. Nothing is shortlisted or sent without a human, the screener is told to ignore protected attributes, and every agent step is recorded in the audit timeline and in LangSmith.
