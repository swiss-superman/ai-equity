---
description: Always load these instructions for all files in this workspace — they define the project architecture, coding standards, and the measurement rules this repository follows.
applyTo: '**'
---
# AI Equity Research Platform (Minerva): Copilot Instructions

## 1. What this repository is

An equity research platform for Indian listed companies (NSE/BSE). It answers
questions over annual reports and market data with LLM agents backed by
retrieval over the filings, and it carries the benchmark and the paper that
measure how well it does that.

Two names are in use. The platform is **Minerva** in the README, the paper and
`research/`. The chat prompt still calls the assistant **Iris**, and that name
appears in `src/agents/prompts/orchestrator.py` and `src/agents/single_agent.py`.
Leave the prompt text alone unless you intend to re-run the benchmark: the
recorded results were produced with it.

The measured result is narrow and the repository should not claim more. The
multi-agent pipeline and a single ReAct agent with the same model find the right
number at the same rate (73.1% on the paired set). The pipeline's advantage is
that the gold page reaches the answer (55.8% vs 23.1%), mostly through a source
list that code appends rather than through the model's own citation.

## 2. Tech stack

| Layer | What is actually used |
|---|---|
| **Frontend** | React 19, TypeScript, Vite 6, plain CSS with design tokens in `index.css`, Recharts, Vitest |
| **Backend** | Python 3.11+, FastAPI, Pydantic v2, Uvicorn, SQLAlchemy 2, Alembic |
| **Agents** | LangGraph + `deepagents`, six sub-agents, one router |
| **Vector store** | Qdrant (`company_filings`, `user_uploads`) |
| **Relational** | PostgreSQL; Redis for caching and the Celery broker |
| **LLM** | Ollama by default (`deepseek-r1:8b`, `nomic-embed-text` at 768-d); OpenAI, DeepSeek and Groq are configurable |
| **Recorded runs** | `gpt-4o-mini` + `text-embedding-3-small` at 1,536-d, temperature 0.3 |
| **Parsing** | PyMuPDF, pdfplumber, python-pptx, python-docx, openpyxl, BeautifulSoup |
| **Retrieval** | Dense recall, then BM25 rerank over the same candidates |
| **Market data** | `integrations/market_data/` (FMP, FRED, NewsAPI, NewsDataIO, Upstox, Kite) |

There is no Pinecone, no LlamaIndex, no Selenium, no NetworkX and no Sarvam in
this codebase. Do not reintroduce them from older documents.

## 3. Layout

```
/
├── backend-ai/                 # the whole Python service
│   ├── src/
│   │   ├── app/                # app factory, lifespan, middleware, routers
│   │   ├── agents/             # orchestrator, single_agent, prompts, subagents, tools
│   │   ├── domains/            # chat, companies, compare, portfolio, news, alerts, ...
│   │   ├── api/                # legacy route shims kept for compatibility
│   │   ├── etl/                # extraction, cleaning, chunking, refresh tasks
│   │   ├── services/           # Qdrant, rerank, grading, cost ledger, collectors
│   │   ├── db/                 # engine, session, SQLAlchemy models
│   │   ├── llm/                # provider and embedding factory
│   │   ├── integrations/       # external providers (market data)
│   │   ├── external_apis/      # compatibility wrappers over integrations
│   │   ├── config.py           # Pydantic settings
│   │   └── main.py             # entry point
│   ├── scripts/                # indexing, runs, analysis, evidence export
│   ├── tests/                  # pytest suite, mirrors src/
│   └── requirements.txt
├── frontend/                   # React app
│   └── src/{app,features,shared,lib}
├── paper/                      # IEEE .tex, manuscript, evidence CSVs, tables
├── research/                   # questions, corpus manifest, plans, ledger, refactor record
├── outputs/                    # run records and generated tables (ignored)
├── reports_nse/                # the 14 annual reports (ignored)
├── changes/                    # dated change log
└── docker-compose.yml          # Postgres, Redis, Qdrant
```

Routers are mounted at the root (`/chat/query`, `/companies/...`), not under a
global prefix. `/api/v1/status` is the health endpoint.

## 4. Commands

```bash
# infrastructure
docker compose up -d

# backend
cd backend-ai
python -m uvicorn src.main:app --port 8001 --reload

# tests (about 5 s)
python -m pytest

# measurement, in order; the first two can make paid calls
python scripts/index_corpus.py        # embeddings
python scripts/experiment.py m1 --run-id <id>   # a run
python scripts/analyse.py             # tables in outputs/tables/
python scripts/export_evidence.py     # CSVs in paper/evidence/

# frontend
cd frontend
npm install && npm run dev
npm run test        # vitest
npm run lint
npx tsc --noEmit
```

Do not start services, install packages, pull models, or make paid API calls on
your own initiative. The owner runs those and the ledger records them.

## 5. Code style

### 5.1 Python

- Type hints on all function signatures, including return types.
- `async def` for routes, database access and HTTP; use `httpx.AsyncClient`.
- Pydantic v2 models at API boundaries, with `Field(...)` descriptions.
- `logging.getLogger(__name__)`, never `print`.
- Catch and wrap failures at the boundary; return `HTTPException` with a
  meaningful status and message. A malformed filing must not crash the API.
- No formatter is configured. Match the file you are editing; do not reformat
  unrelated lines.

### 5.2 TypeScript and React

- Functional components only. Explicit return types on exported components.
- Strict typing; no `any`. Shared types live in `frontend/src/shared/types/`.
- Styles are plain CSS in `frontend/src/index.css` with CSS variables (`--bg`,
  `--ink`, `--brand`, `--line`, ...). Use those tokens; there is no Tailwind and
  no `cn()` helper.
- Keep data fetching in the feature's `api/` module, not in components.
- `kebab-case` for utility files, `PascalCase` for components.

### 5.3 API

- One router per domain, mounted in `src/app/routers.py`.
- Explicit `response_model` on every route.
- Dependency injection for sessions and shared services.
- Do not add a `/api/v1` prefix to a new domain router without changing the
  frontend client and the tests in the same commit.

## 6. Agent and retrieval rules

- Six sub-agents: `company-analysis`, `comparison`, `portfolio`,
  `news-sentiment`, `doc-insight`, `thematic-discovery`. `doc-insight` is only
  mounted when a document is in scope (`include_doc_insight`).
- Prompts live in `src/agents/prompts/`, one module per route. Do not inline
  long prompts in Python.
- The orchestrator never sees a sub-agent's tool results. Page numbers reach the
  answer through the collector in `src/services/citation_collector.py`, and
  `ensure_page_citations` appends a `**Sources**` footer when the answer
  contains no page reference.
- Chunking is 512 words with 50 words of overlap (`src/etl/text_processor.py`).
  Do not change it without re-indexing and re-running; the paper reports this
  setting.
- Retrieval is dense recall followed by a BM25 rerank over the same candidates.
  There is no second embedding call and no reindex.
- The agent loop is bounded by `agent_recursion_limit` (50 in `config.py`), so a
  search that does not stop fails with an error instead of running without
  bound. Recorded failures of that kind are reported as missing turns, not as
  wrong answers.

## 7. Measurement and evidence rules

These are the rules that keep the paper honest. Breaking one invalidates a
number rather than a test.

- **Gold is programmatic.** Values and pages come from the statement pages with
  word coordinates. Never introduce expert labels.
- **Every recorded result names its provider and model.** Do not present an
  `ollama` result as if it came from the OpenAI runs.
- **Do not commit run logs.** `outputs/` is ignored; the handover archive is a
  zip in the repository root. The per-question CSVs in `paper/evidence/` and the
  tables in `paper/tables/` are committed, and they must stay consistent with
  the records. Both are generated by `export_evidence.py` and `analyse.py`; do
  not edit them by hand.
- **The ledger is committed.** `research/cost_ledger.jsonl` records every paid
  call. If you make one, it is appended; do not edit history.
- **Changing a prompt, a tool or the grader invalidates the recorded runs.**
  Either re-run and record the new commit, or state that the number is from the
  earlier commit.
- **A claim needs a file.** If a sentence in the paper cannot be traced to a
  script, a CSV or a git commit, it does not go in the paper.
- **The paper is compiled elsewhere.** `paper/minerva_ieee.tex` is the
  deliverable, and there is no LaTeX toolchain in this environment. Edit the
  source and let the owner compile it.

## 8. Git

- Conventional commits: `feat:`, `fix:`, `docs:`, `refactor:`, `test:`,
  `chore:`.
- Commit completed work before starting the next task. Removal tasks get their
  own commit.
- Do not rewrite or amend published history.

## 9. Testing

- `pytest` from `backend-ai/`; tests mirror `src/`.
- Deterministic fixtures for retrieval: known chunks in, expected hits out.
- Frontend: Vitest + Testing Library (`npm run test`).
- Manual end-to-end scripts (`test_e2e_full_flow.py`, `test_etl_pipeline.py`,
  `test_real_pdf_pipeline.py`) need a running stack and are not part of pytest.

## 10. Boundaries

- **Financial accuracy.** Answer only from retrieved context. If the filing does
  not contain the figure, say so; never estimate a number.
- **Secrets.** No keys in code. `.env` only, and `.env` stays ignored. Frontend
  variables need the `VITE_` prefix.
- **Database safety.** No `DROP`, `TRUNCATE` or ad-hoc schema changes without
  explicit confirmation. Schema changes go through Alembic.
- **Cost.** Paid calls are the owner's decision. Prefer cached results and the
  committed CSVs over a fresh run.
- **Data.** Do not log or return raw filing text in error responses.
