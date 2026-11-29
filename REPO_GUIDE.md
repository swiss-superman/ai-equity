# Repository guide

A map of what is in this repository and what each part is for. If you are new,
read `README.md` first for setup, then this file to find your way around.

Two directories are large and are not in git: `reports_nse/` (the 14 PDFs) and
`backend-ai/.venv/` plus `frontend/node_modules/`. Everything the paper reports
is small and is tracked.

## Top level

| Path | What it contains | Tracked |
|---|---|---|
| `README.md` | Project overview, services, ports, quick start. | yes |
| `GETTING_STARTED.md` | Setup steps in more detail. | yes |
| `AGENTS.md` | Coding guidelines for AI agents working on the repo. | yes |
| `READER_EXPLANATION.md` | Plain-language explanation of the paper: what the numbers mean, what each experiment tested, what is not claimed. | yes |
| `REPO_GUIDE.md` | This file. | yes |
| `backend-ai/` | The backend service: FastAPI, the agents, the ETL and the measurement scripts. | yes |
| `frontend/` | React 19 + TypeScript + Vite UI. | yes |
| `research/` | Benchmark questions, corpus manifest, analysis notes, reproduction guide. | yes |
| `paper/` | The manuscript, the IEEE `.tex`, the evidence CSVs and the generated tables. | yes |
| `outputs/` | Raw run records and generated tables. All ignored; a zip in the repository root holds a copy of the run records. | no |
| `reports_nse/` | The 14 NSE annual reports, 223.6 MB. | no, ignored |
| `uploads/` | Runtime upload directory, created on demand by the app. | no, ignored |
| `workflow_runs/` | Local agent workflow artifacts. | no, ignored |
| `docker-compose.yml` | Postgres, Redis and Qdrant. | yes |
| `pytest.ini` | Root pytest config (same warning filter as `backend-ai/pytest.ini`). | yes |
| `plan.md` | The original project plan. | yes |
| `plans/` | Architecture, schema, ingestion, vector-store and deployment plans. | yes |
| `docs/` | Historical verification and testing notes. | yes |
| `changes/` | Dated change log. | yes |
| `ResearchPlanUP.md` | A working plan, deliberately left untracked. | no |
| `opencode-compose.yml` | Local harness configuration, deliberately left untracked. | no |

## `backend-ai/`

The service. Start it with `uvicorn src.main:app --port 8001` from this
directory.

| Path | What it contains |
|---|---|
| `src/agents/` | The agent layer: `orchestrator.py` (router and sub-agent dispatch), `single_agent.py` (the N1 baseline), `prompts/` (one prompt per route), `tools/` (company resolver, vector search, financials, calculator, news, portfolio), `memory.py`, `state.py`. |
| `src/domains/` | Feature services: `chat/` (the query path, uploads), `companies/`, `compare/`, `portfolio/`, `alerts/`, and the rest. |
| `src/etl/` | PDF extraction, cleaning, chunking and the ETL tasks. |
| `src/services/` | Shared services: Qdrant access, lexical rerank, answer grading, cost ledger, usage and tool collectors. |
| `src/api/` | HTTP routes. |
| `src/db/` | SQLAlchemy models and session handling. |
| `src/llm/` | Provider setup. |
| `src/external_apis/`, `src/integrations/` | Market-data and broker clients. |
| `src/app/`, `src/config.py`, `src/main.py` | App factory, settings and entry point. |
| `alembic/` | Database migrations. |
| `tests/` | The pytest suite, 329 tests. |
| `scripts/` | Measurement and maintenance scripts, listed below. |
| `CHANGES.md` | Detailed change log with the measured results behind each fix. |
| `HOST_RUNBOOK.md` | How to index, run and analyse, with the exact commands and spend. |
| `DEEP_AGENT_ARCHITECTURE.md` | How the agent layer is put together. |
| `test_*.py` (repo root of `backend-ai/`) | Manual end-to-end scripts, not part of pytest. They need a running stack. |

### `backend-ai/scripts/`

| Script | What it does |
|---|---|
| `build_corpus_manifest.py` | Writes `research/corpus_manifest.json` with a SHA-256 per PDF. |
| `index_corpus.py` | Embeds and loads the filings into Qdrant. Resumable. |
| `make_questions.py` | Reads the statement pages and writes `research/questions.json`. No model call. |
| `experiment.py` | Runs a suite (`m1`, `n1`, `m2`, `m3`, `m4`) and writes `outputs/runs/<run-id>/`. |
| `analyse.py` | Builds the accuracy, retrieval, routing, abstention and ablation tables. |
| `export_evidence.py` | Turns the run records into the per-question CSVs in `paper/evidence/`. |
| `regrade_run.py` | Re-grades a stored run after a grading change, without calling a model. |
| `diagnose_companies.py` | Shows which company row owns the indexed filings. No model call. |
| `seed_db.py` | Seeds the demo companies and the demo financial rows. |
| `live_g1.py`, `g1_smoke.py`, `g2_*.py` | Manual smoke tests against a running stack. |

## `research/`

| Path | What it contains |
|---|---|
| `questions.json` | The benchmark: 58 main questions (21 derived), 10 period pairs, 10 controls, 7 abstention questions, each with its gold value and pages. |
| `corpus_manifest.json` | The 14 filings, 7 companies, 5,581 pages, with SHA-256 per file. |
| `REPRODUCE.md` | How to rebuild the benchmark and re-run each measurement. |
| `routing_probe.json` | The 18 labelled prompts used by the route-selection probe. |
| `failure_taxonomy_m1-02.md` | The hand coding of all 26 main-set misses. |
| `REFACTORING.md` | What was broken, what was changed and which evidence supports each change. |
| `cost_ledger.jsonl` | Every paid call, 492 entries, $1.751407 total. This is the receipt for the spend in the paper. |
| `ResearchPlan.md`, `Phase_2_Plan.md`, `FINAL_PHASE_PLAN.md` | Planning documents from different phases. |
| `Minerva.pdf`, `OriginalPaper.pdf` | Earlier manuscripts. Ignored, not part of the current paper. |
| `chunks/` | Chunk cache. Ignored and rebuildable. |

## `paper/`

| Path | What it contains |
|---|---|
| `minerva_ieee.tex` | The submission: IEEE conference format, self-contained, 10 tables and 2 figures. |
| `manuscript.md` | The same content as Markdown, with fuller prose. |
| `evidence/` | Four per-turn CSVs (`m1-02_main`, `n1-02_main`, `ablation_pairs`, `abstention_2x2`) and a README explaining where each number came from. |
| `tables/` | The generated tables, copied from `outputs/tables-final/`. |
| `README.md` | Notes on the paper directory. |
| `templates/` | The IEEE template. Untracked, third-party. |

## `outputs/`

| Path | What it contains | Tracked |
|---|---|---|
| `runs/<run-id>/` | One directory per run: `manifest.json` (commit, model, hashes, packages), `summary.json`, `turns.jsonl` (the full per-turn record, including answers and tool calls). | no |
| `archive/` | The pre-fix calibration run, kept for comparison. | no |
| `tables/`, `tables-final/` | Generated tables. `tables-final` is what `paper/tables/` was copied from. | no |

The run records are paid artifacts and stay out of git. A zip of `outputs/`,
the ledger and the console logs is kept in the repository root for handover if
the raw records are ever requested.

## Data that is not in git

| Path | Size | Why |
|---|---:|---|
| `reports_nse/` | 223.6 MB | The 14 annual reports. Public NSE filings; `research/corpus_manifest.json` has the name and SHA-256 of each. |
| `backend-ai/.venv/` | 6.5 GB | Python virtual environment. |
| `frontend/node_modules/` | 271 MB | Node dependencies. |
| `research/chunks/` | — | Chunk cache, rebuildable from the PDFs. |
| `uploads/` | — | Runtime uploads, created on demand. |

## The evidence chain

Every number in the paper can be followed in one direction:

1. `research/questions.json` — the question and its gold value and pages.
2. `outputs/runs/<run-id>/turns.jsonl` — what the system answered, on which
   pages, at what cost. (Not in git; the zip has it.)
3. `paper/evidence/*.csv` — the same turn reduced to the columns the paper
   needs. (In git.)
4. `paper/tables/*.md` — the aggregate the paper prints. (In git.)
5. `paper/minerva_ieee.tex` — the number in the text.

## Where to start

- Running the app: `README.md`, then `backend-ai/HOST_RUNBOOK.md`.
- Understanding the paper: `READER_EXPLANATION.md`, then `paper/manuscript.md`.
- Rebuilding the measurements: `research/REPRODUCE.md`.
- Understanding a change: `research/REFACTORING.md` and `backend-ai/CHANGES.md`.
