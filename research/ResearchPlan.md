# ResearchPlan.md — Minerva: Fix Bugs, Prove It Runs, Measure What Is Real

> **Working agreement**
> 1. **Budgeted paid runs.** Recorded results use OpenAI `gpt-4o-mini` for chat and `text-embedding-3-small` for embeddings. The ledger is the authority: warn at $1.50, hard stop at $2.50; the final ledger is **$1.667827**. The $0 claim applies only to the `ollama` configuration, which was not used for these runs. Paid-provider support (OpenAI / Anthropic / Gemini / Groq / DeepSeek) stays in the code.
> 2. **The agent does not download or install anything.** No `ollama pull`, `docker pull`, `pip install`, or model-weight downloads. The agent writes code, tests, and a `HOST_RUNBOOK.md`; the owner runs every command on the host.
> 3. **No domain experts / paid annotators.** Gold labels must be programmatic (filing/XBRL) or market-derived (prices).
> 4. **Bug fixes first, then pytest.** No feature work until the bug-fix batch is in and the owner has run `pytest`.
> 5. **Integrity.** No backfilled or estimated numbers. Unsupported claims are removed, not softened with invented values.

---

## 0. Division of labour

| The agent does | The owner does |
|---|---|
| Edit repo files (bug fixes, tests, config) | Create/activate the venv and `pip install` |
| Add `pytest.ini`, `conftest.py`, test files | Start `docker compose` (Postgres/Redis/Qdrant) |
| Write `HOST_RUNBOOK.md` with exact commands | `ollama pull` the embedding + chat models |
| Static checks: imports, symbol references, grep | Run `pytest`, `test_e2e_full_flow.py`, smoke scripts |
| Write the benchmark/eval scripts | Run the eval scripts and paste outputs |
| Report what changed and what to run | Decide which local model to use |

The agent has no Python runtime in this sandbox, so it cannot execute `pytest`. That is expected: the owner runs it and reports the result.

---

## 1. Paper status (why the plan looks like this)

`OriginalPaper.pdf` and `Minerva.pdf` are the **same paper** — same title, authors, abstract, and every reported number.

| | `OriginalPaper.pdf` | `Minerva.pdf` |
|---|---|---|
| Pages | 38 | 25 |
| Provenance | Turnitin "AI Writing Submission" — **66% AI-generated**; M.S. Ramaiah repository cover on p. 38 | Clean manuscript, no Turnitin marks |
| Claims | 80% info in filings; 768-d nomic; 500-token/100-overlap; **7** sub-agents; 11 causal chains; 19 sectors; GDELT; expertise-adaptive RAG | Identical |
| Table 2 (causal chains) | **Present**, p. 21 | Body missing from text layer |
| Table 3 (tech stack) | **Present**, p. 24 | Body missing |
| Tables 4–7 | Present with numbers | Same numbers |
| Table 8 (expert panel) | Present, 3 analysts × 60 responses, composite 4.21 | Same claims in §8.6 |

**Conclusion:** they do not diverge. `OriginalPaper.pdf` is the complete source of truth; `Minerva.pdf` is a condensed derivative that lost Tables 2–3 in layout. Neither is better on claims; both are unsupported by the code. The Turnitin history means any journal submission must be rewritten from scratch.

### 1.1 What the code actually contains

- **6 sub-agents**, not 7. No Causal Detective.
- **No** GDELT, commodity ingestion, causal KB, 19×K exposure matrix, `seed_causal_data.py`, or `get_market_hidden_patterns()`.
- **Dense retrieval only**; no BM25, no hybrid, no reranker; filters only `company_id` / `filing_type`.
- **No page numbers in ETL chunks** (the PDF parser concatenates pages).
- **No JWT/RBAC/rate limiting.** React + Vite, not Next.js. 10 domain modules, not 6. Monolith, not microservices.
- Chunking is **512 words / 50 overlap** (filings), not 500/100 tokens.
- Enrichment is **once per document**, stored in `Filing.metadata_`, not per chunk and not in Qdrant.

### 1.2 What is publishable under these constraints

| Route | Venue type | Requirement | Fit |
|---|---|---|---|
| Q1/Q2 research article, no experiments | — | — | **No.** Desk-reject. |
| **Software paper** | SoftwareX (Q2), JOSS, J. Open Research Software | Working build, tests, docs, one usage example | Good, after the gates |
| **Dataset paper** | Data in Brief (Q2), NeurIPS D&B, LREC-COLING | Released benchmark + baselines + validation | Good, if Phase 2 is done |
| **Replication / negative result** | ReScience C, workshops | Run the runnable subset; report honestly | Fair, and genuinely novel |
| **Preprint / thesis** | arXiv, SSRN, institute repository | None | Already exists |
| Expert panel (§8.6) | — | 3 analysts | **Out of scope** (no experts) |

---

## 2. Phase 0 — Fix the bugs, then run pytest

> This is the only thing to work on first. No benchmarks, no new features, no model downloads.

### 2.1 Session 1 deliverable

1. A **bug-fix batch** touching the files in §2.2.
2. **New tests** that fail on the current code and pass after the fix (§2.3).
3. `pytest.ini` + `conftest.py` so `pytest` runs from `backend-ai/` without live services.
4. Missing runtime deps added to `requirements.txt` (declared only — the owner installs).
5. `HOST_RUNBOOK.md` with the exact commands the owner runs (§2.4).
6. A short **CHANGES.md** listing every file touched and why.

### 2.2 Bug-fix batch (verified against the code)

| # | Bug | Evidence | Fix |
|---|---|---|---|
| B1 | `get_latest_financials` calls undefined `service` | `src/agents/tools/financial.py:29`; `calculate_ratios` correctly does `service = FinancialService(db)` | Add `service = FinancialService(db)` before the call |
| B2 | `VectorService` swallows every exception and returns `[]`; `_embed_text` returns a zero vector | `src/services/vector_service.py:83-84,132-133,190-202` | Log with stack trace; raise `RetrievalError` when `APP_ENV=experiment`; add an embedding health probe |
| B3 | Qdrant point IDs are `uuid4()` → every re-index duplicates the corpus; load errors return `0` silently | `src/etl/load_task.py:72` and the final `except` | Deterministic ID = `sha1(filing_id + chunk_index)`; re-raise on failure |
| B4 | Duplicate `generate_document_embeddings` | `src/etl/embedding_generator.py:26` and `:46` | Remove one. **The bodies are identical, so this is hygiene, not a behavior bug.** |
| B5 | PDF pages concatenated; page numbers lost | `src/etl/document_processor.py:54-63` | **Defer** to Stage 3 (needed only for citations) |
| B6 | CI imports a non-existent module | `.github/workflows/backend.yml` → `src.integrations.market_data.routes` | Replace with `create_app()` smoke import |

**Not bugs, do not "fix":**
- The paid-provider code paths (`src/llm/`, `src/config.py`) are correct and stay.
- `deepagents` instead of raw LangGraph is a valid implementation choice.
- 512-word chunking is a choice, not a crash; it is handled later as a claim/implementation decision.

### 2.3 Tests to add

| Test file | Asserts |
|---|---|
| `tests/agents/tools/test_financial_tool.py` | `get_latest_financials` calls `FinancialService.get_latest_financials` with the resolved UUID; returns the service result; returns a clean error on empty result |
| `tests/services/test_vector_service_errors.py` | A failing embedder raises in experiment mode instead of returning `[]` / zeros; a successful probe returns a 768-d non-zero vector |
| `tests/etl/test_load_task_ids.py` | Same `(filing_id, chunk_index)` → same point ID; re-load does not duplicate; an upsert failure propagates |
| `tests/etl/test_embedding_generator.py` | Only one `generate_document_embeddings` definition exists (via `inspect.getsource` / `hasattr` count) |

Tests must not touch Postgres, Qdrant, or Ollama; mock them.

### 2.4 `HOST_RUNBOOK.md` (the owner runs this)

```bash
# 1. Environment
cd backend-ai
python3.11 -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\activate
python -m pip install --upgrade pip wheel setuptools
pip install -r requirements.txt

# 2. Infrastructure (if not already running)
docker compose up -d                 # postgres, redis, qdrant

# 3. Local models (owner pulls; the agent never does)
ollama pull nomic-embed-text
ollama pull qwen2.5:7b-instruct      # or any chat model you prefer

# 4. Config
cp .env.example .env
# set LLM_PROVIDER=ollama and OLLAMA_BASE_URL=http://localhost:11434
python scripts/seed_db.py

# 5. Run the tests
PYTHONPATH=. pytest tests -q
```

If `pytest` fails on collection, paste the first traceback; that is the next fix batch. Do not start benchmarks until this is green.

### 2.5 Gates

**G0 — imports and tests**
```bash
python -c "import src.main; print('ok')"
PYTHONPATH=. pytest tests -q
```

**G1 — one filing, no crash** (after G0)
```bash
python -c "from src.etl.transform_task import ETLTransformTask; print('ok')"
```
Then ingest one text-native PDF and confirm: chunks > 0, embeddings non-zero, Qdrant count == chunk count, second run does not duplicate.

**G2 — end-to-end answer** (after G1)
Ask one factual question through `/chat`; record exactly where it breaks (no citation, `"Unknown"` company, empty retrieval). That list defines Stage 3.

---

## 3. Stage 3 — Only the features a measurement needs

Do these **only after G2**, and only if a Phase 1–3 measurement requires them.

| Feature | Needed for | Effort |
|---|---|---|
| Per-page parsing + `page_number`, `company`, `year` in chunks | citations, metadata filtering | 1–2 days |
| Qdrant payload indexes (`company_id`, `filing_type`, `year`, `section`, `has_red_flag`) | metadata-filtered retrieval | 0.5 day |
| Token chunking (`tiktoken`, 500/100) **or** change the paper to 512 words/50 | claim consistency | 1 day |
| BM25 + RRF hybrid (local, `rank_bm25`) | retrieval comparison | 1–2 days |
| Local reranker (`BAAI/bge-reranker-base`) | optional ablation | 0.5 day |

**Out of scope:** causal engine, GDELT, exposure matrix, 7th agent, JWT/RBAC, Next.js migration, microservices, expert panel.

---

## 4. Phase 1 — Zero-cost measurements on the current system

After G2. No new features, no experts, no paid API.

### M1 — Latency and token cost (local)
- 5 query tiers × 20 queries; 5 warm-ups discarded.
- Report p50/p95, tokens/query, wall-clock, model name/version, hardware.
- Do **not** compare to the paper's 16-core/64 GB/1 GPU numbers.
- Report cost as **$0 local compute**; optionally kWh if a meter exists.

### M2 — Routing stability (no human labels)
- 6 intents × 10 templates = 60 base queries.
- Variants: paraphrase, typo, ticker↔name, Hinglish, follow-up.
- Measure top-1 route consistency and Thematic↔Comparison confusion.
- This replaces Table 5's human labels with a transparent proxy; label it as such.

### M3 — Retrieval smoke test (author-checked)
- 20 questions over 5 filings, each with a page number.
- Dense-only MRR@10 and page-hit@k. A sanity check, not the final benchmark.

### M4 — Failure taxonomy
- Fault injection: missing PDF, bad UUID, empty Qdrant, Ollama down, zero embedding, malformed JSON.
- Seed with the real failed run in `workflow_runs/2026-03-22/`.

---

## 5. Phase 2 — A programmatic benchmark (no annotators, no API)

### 5.1 Gold extraction
- Parse each filing; locate financial statement tables (XBRL or statement pages).
- Extract `(company, consolidated/standalone, metric, period, value, unit, page)`.
- Normalize `₹`, `crore`, `lakh`, `FY24`, `March 31, 2024`.
- Keep only tuples whose value appears verbatim on exactly one page → unambiguous gold.

### 5.2 Question generation
- Templates per metric type (no LLM needed):
  - "What was {company}'s {metric} in {period}?"
  - "By how much did {metric} change between {p1} and {p2}?"
  - "Which segment contributed most to {metric} in {period}?"
- Target: **120 questions / 30 filings / 6 sectors**.

### 5.3 Automatic grading
- **Answer:** numeric exact match after normalization (0.5% tolerance).
- **Citation:** cited page must contain the gold value string.
- **Abstention:** 20 questions whose answer is absent → "not found" is correct.
- **Retrieval:** MRR@10, Recall@1/3/5/10 against gold page/chunk.
- No LLM judge required. If used, calibrate on 30 author-checked items and report agreement.

---

## 6. Phase 3 — Novel measurements that need no experts

| # | Measurement | Method | Why novel |
|---|---|---|---|
| N1 | **Multi-agent vs single-agent** | Same local model, same tools, same benchmark; compare accuracy, citation rate, latency, tokens | Tests the paper's central claim, never measured |
| N2 | **Thematic exposure co-movement** | Seeded `direct`/`indirect` theme→company labels; regress returns on theme proxies (crude, steel, rates); compare indirect vs matched non-exposed | Tests "hidden insights" **without** GDELT or a causal engine |
| N3 | **Routing stability** | M2 | Consistency under paraphrase is unreported |
| N4 | **ETL ablation for Indian documents** | Fixed vs section-aware chunking; table extraction on/off; rupee/crore normalization on/off | Domain-specific, reproducible |
| N5 | **Local model comparison** | 3 local models on the same 50 queries | Shows whether 6 agents is affordable at $0 |
| N6 | **Failure taxonomy** | M4 | Honest systems contribution |

**Recommended package: N1 + N2 + the Phase 2 benchmark.** All labels come from the filing or the price series.

---

## 7. Scope decisions

| Item | Decision |
|---|---|
| Paid providers (OpenAI/Anthropic/Gemini/Groq/DeepSeek) | **Code support kept**; OpenAI is used for the recorded runs (`gpt-4o-mini` + `text-embedding-3-small`, ledger **$1.667827**); the other providers are not invoked |
| OpenAI embedding ablation | Not an ablation: `text-embedding-3-small` (1536-d) is the recorded embedding; no second embedding model was run |
| Table 5 human routing labels | Replace with M2 stability |
| Table 6 (causal detection) | Drop; replace with N2 |
| §8.6 expert panel | Drop |
| 7th sub-agent / causal engine / GDELT | Out of scope; remove the claims |
| JWT/RBAC/Next.js/microservices claims | Correct or remove in the paper |
| Numbers from the original Tables 4–8 | Cannot be reproduced; re-measure or remove |

---

## 8. Timeline

| Day | Work | Output |
|---|---|---|
| 1 | Bug-fix batch B1–B4, B6 + tests + `pytest.ini`/`conftest` + `HOST_RUNBOOK.md` | Code ready; owner runs `pytest` |
| 2 | Triage pytest output; fix collection/import failures | **G0** green |
| 3 | One filing E2E | **G1/G2**, failure list |
| 4 | Page metadata + payload indexes | citations work |
| 5 | Gold extraction + normalization | 120 tuples |
| 6 | Question generation + grading harness | benchmark v0 |
| 7 | Retrieval comparison | first real Table 4 |
| 8 | N1 ablation + M2 stability | two tables |
| 9 | N2 co-movement + M1 latency | two tables |
| 10 | Analysis, error analysis, paper rewrite decision | final report |

---

## 9. Risks

| Risk | Impact | Mitigation |
|---|---|---|
| No GPU / small RAM | 7B models slow | Use 3B–7B quantized; report hardware; no comparison to paper |
| Local model quality | Weaker routing/answers | Report model/version; treat as a constraint |
| PDF quality (scans, merged tables) | Gold extraction fails | Select text-native filings; document exclusions |
| XBRL unavailable | Fewer gold tuples | Fall back to statement pages; report coverage |
| `pytest` collection errors | Blocks everything | Fix in batch; paste traceback; iterate |
| Turnitin 66% flag | Journal rejection | Rewrite from scratch |
| Scope creep into causal engine | Misses deadline | Hard cut; N2 covers the premise |

---

## 10. Reporting rules

1. Every number has a `run_id` with `config.json` (model, seed, chunking, embedding model, corpus hash), `predictions.jsonl`, `metrics.json`, `environment.txt`.
2. Record `cost_usd: 0`, `compute: local`, and the exact local model tag.
3. Report 95% bootstrap CIs; n and support per class.
4. Publish the benchmark construction method, gold tuples, and hashes.
5. Report negative results.
6. Rewrite abstract/conclusion to measured values; delete unsupported tables.

---

## 11. Appendix A — File map

| Concern | File(s) |
|---|---|
| Orchestrator / sub-agents | `backend-ai/src/agents/orchestrator.py`, `agents/subagents/*.py`, `agents/prompts/*.py` |
| Tools | `backend-ai/src/agents/tools/*.py` |
| ETL | `backend-ai/src/etl/{transform_task,load_task,text_processor,document_processor,enricher,embedding_generator}.py` |
| Vector retrieval | `backend-ai/src/services/vector_service.py` |
| Providers (kept) | `backend-ai/src/llm/`, `backend-ai/src/config.py` |
| Chat / compare / portfolio / news | `backend-ai/src/domains/{chat,compare,portfolio,news}/service.py` |
| DB models | `backend-ai/src/db/models.py` |
| Celery | `backend-ai/src/celery_app.py` |
| CI | `.github/workflows/backend.yml` |
| Papers | `research/Minerva.pdf`, `research/OriginalPaper.pdf` |

---

## 12. Appendix B — Run manifest

```json
{
  "run_id": "2026-12-01T10-00-00_retrieval_dense",
  "git_commit": "...",
  "python": "3.11.x",
  "cost_usd": 0,
  "compute": "local",
  "config": {
    "chunk_size_tokens": 500,
    "overlap_tokens": 100,
    "embedding_model": "nomic-embed-text",
    "embedding_dim": 768,
    "llm_provider": "ollama",
    "llm_model": "qwen2.5:7b-instruct",
    "temperature": 0.0,
    "seed": 42,
    "corpus_hash": "sha256:..."
  },
  "environment": {"cpu": "...", "ram_gb": 16, "gpu": "..."},
  "metrics": {"mrr": 0.0, "recall@10": 0.0, "n": 120, "ci95": [0.0, 0.0]}
}
```
