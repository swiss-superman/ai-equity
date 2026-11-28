# Change log — all work to date

Repository: `ai-equity` (`/data`)
Backend: `backend-ai`
Sessions covered:

| Session | Date | Scope |
|---|---|---|
| 1 | 2026-11-26 | Bug-fix batch B1–B6, test bootstrap, runbook |
| 2 | 2026-11-27 | Page provenance, payload indexes, additivity audit |

Constraints in force for both sessions:

- **$0 LLM spend** for the study. Local Ollama is the default path.
- **Paid providers stay supported** (OpenAI / Anthropic / Gemini / Groq /
  DeepSeek). Their code paths were not removed or disabled; they are simply
  not invoked by any script here.
- **No domain experts, no paid annotators.** Gold data must come from filings,
  XBRL, or prices.
- **Bug fixes before features.**
- The agent does not install packages, pull models, or start services.

---

## 1. Verification status

All checks below are offline: no Postgres, Qdrant, or Ollama.

```
$ python -m pytest tests -q
54 passed, 18 warnings in 3.15s

$ python -c "from src.app.factory import create_app; create_app()"
paths 36

$ python -c "import src.main"
src.main ok

$ python scripts/g1_smoke.py
chunks            : 4
embedding dim     : 768
loaded (run 1)    : 4
points (run 1)    : 4
loaded (run 2)    : 4
points (run 2)    : 4
G1 PASS

$ # real PDF, offline
Minerva.pdf -> 25 pages, 20 chunks, page numbers 1..24,
               18 chunks span a page boundary
```

Not verified from this environment: the **live** path (Postgres + Qdrant +
Ollama) and `/chat/query`. Those require the owner's services and are covered
by `backend-ai/HOST_RUNBOOK.md` §6–§7.

---

## 2. Batch 1 — bug fixes (session 1)

### B1 — `get_latest_financials` used an undefined name

`backend-ai/src/agents/tools/financial.py`

`service.get_latest_financials(...)` referenced `service`, which was never
assigned in that function, so every call raised `NameError` and returned the
generic error string. Added `service = FinancialService(db)` before the call,
matching `calculate_ratios`.

### B2 — `VectorService` hid every failure

`backend-ai/src/services/vector_service.py`

- Added `RetrievalError`.
- Added `_fail_loudly` (true when `APP_ENV=experiment`) and
  `_handle_retrieval_error()`, which logs with a stack trace and re-raises in
  experiment mode, returning `[]` only in development.
- `_embed_text` no longer returns an all-zero vector silently: it logs, raises
  in experiment mode, and treats an empty/all-zero provider response as an
  error.
- `_get_client` logs client-init failures instead of swallowing them, and
  raises in experiment mode.
- Replaced the three bare `except Exception: return []` blocks in
  `search_company_filings`, `search_user_upload`, and `thematic_search`.
- Added `health_check()`: embeds a probe string and reports `{ok, dim, norm}`.

Why it matters: a dead Ollama used to look identical to "no relevant
documents". Any retrieval number measured on that code would have been
meaningless.

### B3 — Re-indexing duplicated the corpus; load errors were hidden

`backend-ai/src/etl/load_task.py`

- Qdrant point ids were `uuid4()`, so every re-index appended a new copy of
  every chunk. Added `_point_id()`: a `uuid5` over
  `filing_id (or document_id/company_id) : chunk_id : start_position`.
  `start_position` is included because `chunk_id` is a hash of chunk text, so
  two identical chunks in one filing would otherwise collide.
- Chunks skipped for a missing embedding are counted and logged.
- An upsert failure now re-raises instead of returning `0`, so a partial index
  cannot be reported as success.

### B4 — Duplicate method definition

`backend-ai/src/etl/embedding_generator.py`

`generate_document_embeddings` was defined twice with identical bodies; the
second silently shadowed the first. Removed the duplicate. Hygiene only — no
behaviour change.

### B6 — CI imported a module that does not exist

`.github/workflows/backend.yml`

The smoke step imported
`src.integrations.market_data.routes.ALL_EXTERNAL_ROUTERS`. Replaced with
`create_app()` from `src.app.factory`, which exists and exercises route
registration.

### B5 — deferred, then delivered in session 2

PDF page numbers were dropped by the ETL extractor. Deferred in session 1 as
feature work; implemented in session 2 (see §3).

### Test-infrastructure fixes

`backend-ai/pytest.ini` (new) — `pythonpath = .`, `testpaths = tests`,
`addopts = -q`.

`backend-ai/conftest.py` (new) — forces `APP_ENV=test` and local providers,
clears the `get_settings()` cache after each test.

`backend-ai/tests/app/test_routers_registration.py` — FastAPI 0.165 /
Starlette 1.10 exposes included routers as `_IncludedRouter` proxies, so
`route.path` raised `AttributeError`. Now reads `app.openapi()["paths"]`
(36 paths).

`backend-ai/tests/domains/compare/test_compare_routes_integration.py` — the
response schema gained `local_summary` but the expected-key set was not
updated. Added the key.

### Regression tests added in session 1

| File | Covers |
|---|---|
| `tests/agents/tools/test_financial_tool.py` | B1: service constructed, called with the resolved UUID, DB closed; empty result reported |
| `tests/services/test_vector_service_errors.py` | B2: raises in experiment mode on embedder failure / zero vector / Qdrant failure; degrades in development; `health_check` flags a zero vector |
| `tests/etl/test_load_task_ids.py` | B3: stable ids across runs, distinct ids across filings, identical text at different positions stays distinct, upsert failure propagates |
| `tests/etl/test_embedding_generator.py` | B4: exactly one `generate_document_embeddings` definition |

`backend-ai/scripts/g1_smoke.py` (new) — offline end-to-end check: text filing
→ clean → chunk → deterministic 768-d embeddings → in-memory Qdrant → load
twice; asserts non-zero embeddings, point count == chunk count, no growth on
the second load.

### Dependencies

`backend-ai/requirements.txt` — declared (not installed by the agent):
`ollama`, `tiktoken`, `transformers`, `rank_bm25`, `numpy`, `scipy`, `pandas`,
`PyPDF2`. These are imported by the code (`ollama` in
`embedding_generator.py`, `pandas` and `PyPDF2` in `document_processor.py`)
but were missing from the file, so a clean install could not import the ETL
package.

---

## 3. Batch 2 — page provenance and payload indexes (session 2)

Scope: make a retrieved chunk identifiable ("this sentence is on page 12 of
the TCS FY24 annual report") and make the metadata filters the retrieval layer
already uses actually indexed. Retrieval logic unchanged; chunk size and
overlap remain 512 words / 50.

### 3.1 Page numbers survive PDF parsing

`backend-ai/src/etl/document_processor.py`

- Added `extract_pages_from_pdf()` returning `[{page_number, text}]`
  (1-based), including the markdown table extraction that used to be inlined.
- `extract_text_from_pdf()` is now a join over the same pages, so there is one
  extraction path instead of two.
- `process_document()` returns `{"text", "pages", "file_type"}`. `text` is
  unchanged for existing callers; `pages` is new.
- PPTX yields one "page" per slide (`extract_pages_from_pptx`); DOCX and TXT
  yield a single page. Empty pages are dropped rather than stored as blanks.

### 3.2 The chunker can carry page numbers

`backend-ai/src/etl/text_processor.py`

- New `chunk_pages(pages, **metadata)`. Words are flattened across pages so a
  chunk can still span a boundary, but each chunk records `page_number` (where
  it starts) and `page_end` (where it ends).
- `chunk_text()` keeps its old behaviour and emits no page keys.
- Section detection was reimplemented over word indices instead of character
  slices; `start_position` is now global across the document instead of
  restarting inside each section, so it is unique and stable — which is what
  the Qdrant point id relies on.
- Fixed a latent hang: `overlap >= chunk_size` made `start` not advance. The
  step is now `max(chunk_size - overlap, 1)`.

### 3.3 Transform task

`backend-ai/src/etl/transform_task.py`

- Uses `chunk_pages` when the extractor provides pages, falling back to a
  single page.
- `process_filing` returned `[]` on extraction failure but a dict on success.
  Every caller does `result.get(...)`, so a failed filing raised
  `AttributeError` and was logged as an unexpected error. Now always returns
  `{"chunks": [], "enrichment": {}}`.
- Adds `has_red_flag` to chunk metadata from the enrichment result, so "show
  me filings with governance red flags" is a payload filter.

`backend-ai/src/etl/tasks.py` — filing metadata now includes `company` (name,
looked up once) and `year` (from `filing_date`), both indexed and used by the
agent's filters.

### 3.4 Payload indexes

`backend-ai/src/etl/load_task.py`

- `_ensure_payload_indexes()` creates keyword indexes on `company_id`,
  `company`, `filing_id`, `filing_type`, `section`; integer indexes on `year`
  and `page_number`; a bool index on `has_red_flag`.
- Indexes are created for an existing collection too, not only on first
  creation. An "already exists" error is logged at debug level and does not
  abort the load.

### 3.5 Related duplicate-index fix (uploads)

`backend-ai/src/services/document_processor.py` — user-upload points used
`uuid4()`, the same bug as B3. Re-uploading a file appended a second copy. Now
`uuid5(upload_id : chunk_index)`.

### 3.6 Retrieval output

`backend-ai/src/services/vector_service.py` — `search_company_filings` results
now also carry `company`, `section`, and `page_end`, so the agent can render a
citation without a second lookup.

### 3.7 Housekeeping

`.gitignore` — added `backend-ai/outputs/` so test logs and run artifacts are
not committed.

### 3.8 Tests added in session 2 (15 new, 54 total)

| File | Covers |
|---|---|
| `tests/etl/test_page_metadata.py` | page numbers from TXT and (mocked) PDF, table text preserved, empty pages dropped, chunk page spans, sections preserved, `chunk_text` stays page-free, overlap hang guard, global `start_position` |
| `tests/etl/test_payload_indexes.py` | all eight indexes created on a new and an existing collection; one failing index does not abort |
| `tests/etl/test_transform_task.py` | pages and `has_red_flag` reach chunks, failure returns a dict, missing pages fall back to page 1 |

Offline check on the real paper PDF: 25 pages extracted, 20 chunks, page
numbers 1–24, 18 chunks span a boundary. Expected at 512 words per chunk on
~360-word pages.

---

## 4. Additivity audit (answer given to the owner)

**Verdict: mostly additive, but not purely additive.** Three changes alter an
existing contract, and two change stored data. All of them are deliberate bug
fixes, and none removes a feature.

### Additive, no behaviour change

| Change | Note |
|---|---|
| `process_document()` returns extra `pages` key | `text` still present, same shape otherwise |
| `chunk_pages()` (new method) | `chunk_text()` untouched |
| `page_number`, `page_end`, `company`, `section`, `has_red_flag` in payloads/results | extra keys only |
| Payload index creation | new calls, exceptions caught |
| `health_check()`, `RetrievalError` | new symbols; raising only when `APP_ENV=experiment` |
| `requirements.txt`, `.gitignore` | pure additions |
| `embedding_generator.py` duplicate removal | bodies were identical, so behaviour is identical |
| `financial.py` `service = FinancialService(db)` | the call previously always raised `NameError` |

### Not additive — contract changes (all fixes)

1. **`process_filing()` failure return**: was `[]`, now
   `{"chunks": [], "enrichment": {}}`. The old value crashed its only caller
   (`tasks.py` does `result.get(...)`). Nothing else calls it, but it is a
   changed return type.
2. **`load_chunks()` on upsert failure**: was `return 0`, now raises. A caller
   that treated `0` as "nothing to load" will now see an exception. That is
   the point of the fix, but it is a behaviour change.
3. **`_ensure_collection()` now creates indexes** on every load, including
   existing collections. Extra network calls; failures are swallowed.

Private/internal signature changes: `SemanticChunker._create_chunks` now takes
a word list instead of text (no callers outside the class), and
`start_position` is now document-global instead of per-section. `grep` shows
only `_point_id` and the tests read `start_position`.

### Data migration caveats

- **Existing `company_filings` points are stale.** `start_position` changed,
  so old point ids will not be overwritten by a re-index — drop the collection
  before the first live run. If skipped, two generations of vectors coexist.
- **Existing `user_uploads` points are stale** for the same reason: they were
  `uuid4`, now `uuid5(upload_id:chunk_index)`. Re-uploading a file will add a
  copy rather than overwrite the old one, once.

### Two existing tests were edited, not just added

- `tests/app/test_routers_registration.py`: asserts `app.openapi()["paths"]`
  instead of `route.path`, because Starlette 1.x returns `_IncludedRouter`
  proxies. Slightly weaker — routes marked `include_in_schema=False` would no
  longer be checked.
- `tests/domains/compare/test_compare_routes_integration.py`: added
  `local_summary` to the expected key set; the schema already returned it.

Neither changes product code. The router test could be made stricter by
walking `app.router.routes` recursively.

### One subtle text difference

PDF text is now joined page-by-page with a single `\n`; before, each page and
each table block appended its own trailing newline. `clean_text()` collapses
whitespace, so chunk content is the same, but the raw `doc["text"]` string is
not byte-identical. That matters for verbatim gold-string matching in the
benchmark phase.

If strict additivity is required on items 1–2, compatibility shims can be
added (e.g. keep returning `[]` behind a flag), but the old behaviour is the
bug in both cases.

---

## 5. File inventory

### Modified

```
.gitignore
.github/workflows/backend.yml
backend-ai/requirements.txt
backend-ai/src/agents/tools/financial.py
backend-ai/src/etl/document_processor.py
backend-ai/src/etl/text_processor.py
backend-ai/src/etl/transform_task.py
backend-ai/src/etl/tasks.py
backend-ai/src/etl/load_task.py
backend-ai/src/etl/embedding_generator.py
backend-ai/src/services/vector_service.py
backend-ai/src/services/citation_collector.py
backend-ai/src/services/cache_service.py
backend-ai/src/demo_corpus.py
backend-ai/src/agents/prompts/company.py
backend-ai/src/agents/tools/vector_search.py
backend-ai/src/services/document_processor.py
backend-ai/src/config.py
backend-ai/src/llm/__init__.py
backend-ai/src/agents/memory.py
backend-ai/src/agents/orchestrator.py
backend-ai/src/agents/prompts/orchestrator.py
backend-ai/src/agents/subagents/__init__.py
backend-ai/src/agents/subagents/company.py
backend-ai/src/agents/subagents/doc_insight.py
backend-ai/src/domains/chat/service.py
backend-ai/src/domains/chat/citations.py
backend-ai/src/domains/compare/service.py
backend-ai/tests/app/test_routers_registration.py
backend-ai/tests/domains/compare/test_compare_routes_integration.py
```

### Added

```
backend-ai/pytest.ini
backend-ai/conftest.py
backend-ai/HOST_RUNBOOK.md
backend-ai/CHANGES.md
backend-ai/scripts/g1_smoke.py
backend-ai/scripts/live_g1.py
backend-ai/scripts/g2_query.py
backend-ai/scripts/g2_diagnose.py
backend-ai/scripts/g2_trace.py
backend-ai/scripts/align_reliance_demo.py
backend-ai/scripts/seed_db.py
backend-ai/scripts/live_g1.py
backend-ai/uploads/filings/reliance_annual_report_e2e.txt
backend-ai/test_e2e_full_flow.py
backend-ai/tests/agents/tools/test_financial_tool.py
backend-ai/tests/services/test_vector_service_errors.py
backend-ai/tests/etl/test_load_task_ids.py
backend-ai/tests/etl/test_embedding_generator.py
backend-ai/tests/etl/test_page_metadata.py
backend-ai/tests/etl/test_payload_indexes.py
backend-ai/tests/etl/test_transform_task.py
backend-ai/tests/scripts/test_live_g1.py
backend-ai/tests/agents/test_memory_backend.py
backend-ai/tests/test_llm_timeout.py
backend-ai/tests/domains/chat/test_agent_config.py
backend-ai/tests/agents/test_orchestrator_provider.py
backend-ai/tests/scripts/test_g2_trace.py
backend-ai/tests/services/test_citation_collector.py
backend-ai/tests/agents/tools/test_vector_search_citations.py
backend-ai/tests/domains/chat/test_chat_sources.py
backend-ai/tests/domains/chat/test_citations.py
backend-ai/tests/domains/compare/test_compare_summary.py
backend-ai/tests/services/test_cache_prefix.py
backend-ai/tests/scripts/test_demo_corpus.py
backend-ai/tests/agents/test_company_prompt_provenance.py
backend-ai/tests/agents/test_doc_insight_scope.py
backend-ai/tests/agents/test_routing_prompts.py
changes/2026-11-27_all-changes.md
```

---

## 6. Deliberately not changed

| Item | Why |
|---|---|
| `src/llm/`, `src/config.py` provider paths | Correct; paid providers stay supported |
| `deepagents` orchestration | Implementation choice, not a bug |
| 512-word / 50-overlap chunking | Design choice; changes every stored vector |
| Token chunking (500/100) | Separate decision, needs a re-index |
| BM25 / reranker / causal engine / GDELT | Out of scope for these batches |
| 7th sub-agent, exposure matrix | Out of scope; paper claims to be revised |

---

## 7. How to run

Unit tests need **no** services — no Postgres, no Qdrant, no Ollama, no
uvicorn. Every test mocks its dependencies (including `pdfplumber` and the
Qdrant client).

```bash
cd backend-ai
python -m pytest tests -q          # expect: 54 passed
python scripts/g1_smoke.py         # expect: G1 PASS
```

What needs the live stack:

| Step | Services required |
|---|---|
| `python -m pytest tests -q` | none |
| `python scripts/g1_smoke.py` | none |
| Live ETL (`HOST_RUNBOOK.md` §6) | Qdrant + Ollama |
| `/chat/query` (§7) | Postgres + Qdrant + Ollama + uvicorn |

Before the first live ETL run, drop the stale collection:

```bash
python -c "
from src.etl.load_task import ETLLoadTask
ETLLoadTask()._get_qdrant().delete_collection('company_filings')
print('dropped')
"
```

---

## 8. Session 3 — live G1 follow-up

### 8.1 What the owner's live run showed

`backend-ai/outputs/test_results_live_G1.txt`:

```
chunks 3 embedded 3
loaded 3
```

run twice, same output. That proves the deterministic point id works (no
duplication), but it does **not** exercise the new page path, because the
snippet used `chunk_text` (which by design emits no `page_number`) and a
placeholder `company_id="<uuid>"`.

Consequences:

- the three points have no `page_number`, so page provenance is still
  unverified live;
- their `company_id` is the literal string `"<uuid>"`, so `/chat/query` for a
  real company will never retrieve them.

The runbook §6 snippet was the cause: it predated the page work. Fixed in
§8.2.

### 8.2 `scripts/live_g1.py` (new)

Replaces the heredoc. It:

1. resolves a real `Company` by NSE ticker;
2. creates (or reuses) a `Filing` row keyed by `sha256(file)`;
3. runs `ETLTransformTask.process_filing` with the real company/filing ids
   (`--no-enrich` skips the chat-model call);
4. loads the chunks, then loads them a second time;
5. asserts the point count is unchanged on the second load and grew by
   `len(chunks)` on the first;
6. prints distinct pages, page-boundary spans, sections, the indexed fields,
   and one sample payload.

Usage:

```bash
python scripts/live_g1.py --ticker RELIANCE \
    --file uploads/filings/reliance_annual_report_e2e.txt

python scripts/live_g1.py --ticker TCS --file /path/to/filing.pdf \
    --filing-type annual_report --year 2024 --no-enrich
```

### 8.3 Runbook correction

`backend-ai/HOST_RUNBOOK.md` §6 now uses the script, states that `chunk_pages`
(not `chunk_text`) is the page-aware path, and lists the expected live output
including `indexed` fields.

### 8.4 Known gap found while preparing G2

`src/domains/chat/service.py` returns `response`, `tokens_used`, `session_id`,
and `data_sources`, but never `sources`. `QueryResponse.sources` therefore
always serialises as `[]`. Even when retrieval succeeds, the API cannot return
structured citations — the model can only mention a page in prose. This is the
first expected G2 failure and the first follow-up change.

### 8.5 Test runtime observation

The owner's suite took 583 s (9:43) versus ~3 s in the agent sandbox; no
individual test is slow there. Likely a host/disk effect rather than a code
path. Worth running once with `pytest --durations=15` to confirm before the
benchmark phase, where latency will be measured.

### 8.6 First live run of `live_g1.py` — two fixes

The page path worked: the PDF run printed 20 chunks, 18 distinct page numbers,
18 page-boundary spans, and the expected sections. Both runs then crashed at
the same place:

```
qdrant_client.http.exceptions.UnexpectedResponse: 404
{"status":{"error":"Not found: Collection `company_filings` doesn't exist!"}}
```

Cause: the script called `count()` **before** the loader created the
collection, and the owner had just dropped it. Fixed by calling
`_ensure_collection()` first and by treating a missing collection as 0 in
`_count()`.

Also fixed: the first-run delta check assumed a fresh collection. Re-running
the same file legitimately grows the count by 0, so the delta is now
informational and only "second load changed the count" is a hard failure.

### 8.7 Missing database driver

`pip install -r requirements.txt` did not provide the Postgres driver on the
owner's machine. Root cause: SQLAlchemy **2.1** maps `postgresql://` to
`psycopg` 3, while `requirements.txt` only declared `psycopg2-binary`.
`psycopg[binary]>=3.2.0` is now declared alongside it (3.14 has wheels for
psycopg 3, not psycopg2).

### 8.8 Tests

Three tests added for `_count`: missing collection → 0, normal count passes
through, other errors re-raise. Suite is now **57 passed**.

### 8.9 Live G1 confirmed

Both live runs pass after 8.6/8.7:

- Reliance text filing: 3 chunks, 1 page, `before=0 after=3 after_second=3`,
  all eight payload indexes present.
- TCS on the 25-page paper PDF: 20 chunks, 18 distinct pages, 18
  boundary-spanning chunks, `before=3 after=23 after_second=23`.

Page provenance and index creation are therefore verified against real Qdrant,
not only mocks.

### 8.10 `scripts/g2_query.py` (new)

Diagnostic for G2. Resolves `testuser` (or an email/UUID) to a UUID, POSTs to
`/chat/query`, and prints:

- wall-clock latency and token count,
- the answer text,
- the structured `sources` list,
- whether the prose mentions a page at all.

It exits 0 whenever the API answered, 1 on transport/HTTP error — it is a
diagnostic, not a gate. `HOST_RUNBOOK.md` §7 now uses it instead of a heredoc.

---

## 9. Session 4 — deepagents 0.7 and the delete mismatch

### 9.1 `/chat/query` returned HTTP 500

```
backend must be an initialized backend instance. Backend factories were
removed in deepagents 0.7; pass StateBackend(), CompositeBackend(...), or
another BackendProtocol instance instead.
```

`requirements.txt` allowed any `deepagents>=0.4.12`, and the owner's venv
resolved to **0.7.42**. In 0.7:

- `backend=` takes a `BackendProtocol` instance, not a factory;
- `StateBackend()` takes no runtime argument;
- `StoreBackend(namespace=..., store=...)` takes an explicit namespace
  factory and store;
- `CompositeBackend` mounts **strip their prefix**, so a file at
  `/skills/x/SKILL.md` must be stored at `/x/SKILL.md` under the mounted
  backend's namespace.

`src/agents/memory.py` was written for 0.4 (`make_backend(runtime)` returning
`CompositeBackend(default=StateBackend(runtime), routes={"/memories/":
StoreBackend(runtime)})`), so every chat request failed while building the
agent.

Fix:

- `make_backend()` now returns an instance:
  `CompositeBackend(default=StateBackend(), routes={"/memories/":
  StoreBackend(namespace=("memories"), store=store), "/skills/":
  StoreBackend(namespace=("skills"), store=store)})`.
- `_seed_skills()` writes to the `("skills",)` namespace with keys relative to
  the mount (`/<name>/SKILL.md`).
- `get_memory_config()` passes the instance.
- `requirements.txt` now pins `deepagents>=0.7.0,<0.8.0` so a fresh install
  cannot silently land on another incompatible API.

Verified offline: `build_research_agent()` returns a `CompiledStateGraph`, and
all three seeded skills are readable through the composite backend at
`/skills/<name>/SKILL.md`. Three regression tests added in
`tests/agents/test_memory_backend.py`; suite is now **60 passed**.

Note: `uvicorn` caches the agent in `_agent`, so the server must be restarted
after this change.

### 9.2 The cleanup delete removed nothing

The owner's delete printed `remaining: 23`, i.e. it matched no points. Reason:
the first `live_g1.py` run crashed after `db.flush()` but before `db.commit()`,
so its `Filing` row was rolled back on close. The successful re-run created a
**new** filing id, and the payloads carry that new id — not the
`8c8e45cd-…` printed by the crashed run.

Fix in `live_g1.py`: commit and refresh the filing **before** indexing, so the
id is durable even if a later step fails. The stale points themselves can be
removed by filtering on the `company` payload field (see `HOST_RUNBOOK.md`
§6); the runbook snippet now uses `company` rather than a remembered id.

---

## 10. Session 5 — G2 timeout

### 10.1 What happened

`scripts/g2_query.py` printed `REQUEST FAILED: TimeoutError: timed out` after
its 900 s client timeout. A client timeout only closes the socket: the server
was almost certainly still generating. So the run proves nothing about whether
the agent works — only that one turn takes longer than 15 minutes on this host.

Two real defects were found while investigating:

1. `ollama.Client` is created with `timeout=None`, so a single stalled
   generation never raises — it just holds the uvicorn worker open.
2. `agent.invoke` relied on LangGraph's implicit `recursion_limit` of 25, which
   is invisible and not configurable.

### 10.2 Changes (all additive)

- `src/config.py`
  - `ollama_timeout: float = 600.0` — hard cap on one Ollama request.
  - `agent_recursion_limit: int = 25` — the previous implicit value, now
    explicit.
- `src/llm/__init__.py` — `ChatOllama(..., client_kwargs={"timeout": ...},
  async_client_kwargs={"timeout": ...})`.
- `src/domains/compare/service.py` — same timeout on the comparison summary
  model (it already falls back on any exception).
- `src/domains/chat/service.py` — `_agent_config(session_id)` returns the
  LangGraph config including `recursion_limit`.
- `scripts/g2_diagnose.py` (new) — stages A–F with per-stage hard timeouts:
  config, Ollama reachability + pulled models, embedding health, retrieval
  (no LLM), one chat completion, full agent. Prints a summary and the first
  failing stage.
- `scripts/g2_query.py` — a timeout now prints that the server is still
  working and points at the diagnostic, instead of a bare `TimeoutError`.
- `HOST_RUNBOOK.md` §7 — "If G2 times out" section with the model-switch
  guidance.

No provider was removed; `openai`, `deepseek`, and `groq` paths are untouched.

### 10.3 Expected root cause

`LLM_MODEL=deepseek-r1:8b` is a reasoning model. It emits long `think` blocks,
and the deep agent makes several model calls per turn (orchestrator routing,
`resolve_company`, a `task` delegation, sub-agent tool calls, final synthesis).
At CPU-only Ollama speeds that is easily >900 s.

Recommended local default for the gates: `qwen2.5:7b-instruct` (tool-capable,
no reasoning trace) or `llama3.1:8b`. Keep `deepseek-r1:8b` as a reported
"reasoning model" configuration in the paper, not as the interactive default.

### 10.4 Tests

- `tests/test_llm_timeout.py` — timeout is positive, recursion limit is
  positive, and `get_llm()` passes the configured timeout to both clients.
- `tests/domains/chat/test_agent_config.py` — the agent config carries the
  session thread id and the configured recursion limit.

Suite is now **65 passed**.

---

## 11. Session 6 — hosted chat model (OpenAI gpt-4o-mini)

### 11.1 Why

The local gate could not finish a turn in 900 s. The owner supplied an OpenAI
key, so the chat model is now `gpt-4o-mini` for the gates. Embeddings stay
local (`nomic-embed-text`, 768 dim), so the Qdrant collection is untouched and
no re-index is required.

### 11.2 Code changes (additive)

- `src/agents/orchestrator.py` — `_get_model_kwargs()` now builds an explicit
  `ChatOpenAI(model=..., api_key=s.openai_api_key, temperature=...)` for
  `llm_provider == "openai"`, matching the existing DeepSeek and Groq branches.
  Previously OpenAI relied on the `"openai:gpt-4o-mini"` string, which only
  works when `OPENAI_API_KEY` happens to be in `os.environ`.
- `scripts/g2_diagnose.py` — provider-aware. Stage B is now "provider": it
  probes `/api/tags` only for Ollama, and otherwise verifies the hosted key is
  present. Stage C skips the Ollama embedding probe when
  `EMBEDDING_PROVIDER=openai`. Stage A prints whether each provider key is set
  (never the value) plus `agent_recursion_limit`.
- `.env` — `LLM_PROVIDER=openai`, `LLM_MODEL=gpt-4o-mini`,
  `OPENAI_MODEL=gpt-4o-mini`, `OPENAI_API_KEY=` (owner pastes the key). The
  Ollama pair is kept commented directly below for a one-line rollback.
- `HOST_RUNBOOK.md` §7 — "Switching to a hosted chat model".

No provider was removed. `ollama`, `deepseek`, and `groq` remain selectable.

### 11.3 Tests

`tests/agents/test_orchestrator_provider.py` (4 tests): OpenAI model string,
`ChatOpenAI` built from settings, the full agent builds under OpenAI, and the
Ollama provider still uses the string path with no injected model.

Suite is now **69 passed**.

### 11.4 Caveat for the paper

The zero-cost claim is a property of the `ollama` configuration. Every recorded
result must carry its provider/model, and the hosted runs must be reported as
such. `tokens_used` is already returned by `/chat/query` and printed by
`scripts/g2_query.py`, so cost per run is auditable.

---

## 12. Session 7 — G2 answered without data

### 12.1 Observed

`outputs/test_openai_key_swapped.txt`: the API answered in 21.7 s, 3939 tokens,
`sources: 0`, with "I currently don't have access to the latest annual report
of Reliance Industries. If you can upload the document…".

So the switch to `gpt-4o-mini` worked (21.7 s vs >900 s), but the agent did not
use the indexed filing.

### 12.2 What 21.7 s / 3939 tokens implies

That is roughly **one** model call: the orchestrator prompt plus tool schemas
plus a short answer. A real delegation would need at least three calls
(orchestrator → `task`, sub-agent → tools, orchestrator → synthesis) and the
final call would carry the sub-agent report. Strong hint that the orchestrator
answered directly without calling `task`, or delegated and received an empty
result.

### 12.3 `scripts/g2_trace.py` (new)

Prints the full message list in order: role, `tool_calls` with arguments, tool
results, and the final content. Two modes:

```bash
python scripts/g2_trace.py --no-agent   # retrieval only, no LLM cost
python scripts/g2_trace.py              # full trace, one agent run
```

`--no-agent` calls `VectorService.search_company_filings` for RELIANCE
directly. That bisects the failure:

- hits > 0 → retrieval is fine, the bug is routing/prompting;
- hits == 0 → retrieval is broken (company_id filter or query embedding).

Three tests for the `_short` helper. Suite is now **72 passed**.

---

## 13. Session 8 — G2 misrouting (root cause found)

### 13.1 Evidence

`outputs/test_reliance_failing`:

```
=== retrieval (no model) ===
hits    : 3
  score 0.7839 | page 1 | Reliance Industries Limited — Annual Report 2023
  score 0.739  | page 1 | Management Discussion and Analysis: Revenue has grown by 20% to ₹80,000 Cr...
```

Retrieval is correct. The agent trace shows the failure:

```
[02] ai   -> tool_call resolve_company {"name_or_ticker": "Reliance Industries"}
[03] tool {"company_id": "f392750f-...", "ticker_nse": "RELIANCE"}
[04] ai   -> tool_call task {"subagent_type": "doc-insight", ...}
[05] tool "I currently do not have access to the latest annual report..."
[06] ai   "I currently don't have access..."
```

So: the orchestrator resolved the company correctly and then delegated to
**doc-insight**, the upload sub-agent, instead of **company-analysis**, which
owns `search_filings`. With no upload, doc-insight could only ask for one.

Cause: `doc-insight`'s description read "Analyse an uploaded document (PDF, PPT,
annual report) with page-level citations". The phrase "annual report" matched
the query, and the routing guideline ("if the user references an uploaded
document or upload_id") had no counter-rule for indexed filings.

Note also that a sub-agent only receives the `description` the orchestrator
writes for the `task` call, not the original user message. So the sub-agent
cannot see `upload_id=none` and self-correct.

### 13.2 Fixes

Prompt/description:

- `src/agents/subagents/doc_insight.py` — description no longer markets itself
  by document type; it now requires an upload, path, or URL, and says "Do NOT
  use for a company's published filings".
- `src/agents/subagents/company.py` — states that annual reports and quarterly
  results are already indexed and searched by `search_filings`.
- `src/agents/prompts/orchestrator.py` — new "Indexed filings vs. uploads"
  section; `upload_id=none` means doc-insight is not applicable; "never ask the
  user to upload a filing that is already indexed"; and the resolved company
  UUID must be included in the `task` description.

Deterministic guard:

- `get_all_subagents(include_doc_insight=False)` omits the document sub-agent.
- `build_research_agent(include_doc_insight=...)` caches one graph per variant;
  the default remains the full set.
- `ChatService._document_in_scope(query, upload_id)` returns True only when an
  `upload_id` exists, or the query contains an http(s) URL or a
  `.pdf/.pptx/.ppt/.docx/.xlsx/.txt` reference. `process_query` passes that as
  `include_doc_insight`.

With no document in scope, doc-insight cannot do anything anyway, so removing
it from the toolset loses no capability and removes the misroute entirely.

`_build_user_message` now always emits `upload_id=`, as `none` when absent.

### 13.3 Tests

- `tests/agents/test_doc_insight_scope.py` — 6 parametrised cases for scope,
  subagent-list variants, and separate caching.
- `tests/agents/test_routing_prompts.py` — prompt/description invariants.
- `tests/domains/chat/test_agent_config.py` — context line with and without an
  upload.

Suite is now **89 passed**.

---

## 14. Session 9 — the answer arrived, from the wrong table

### 14.1 Evidence

`outputs/test_reliance_output.txt`. Routing is fixed (`doc-insight mounted:
False`, `task` → `company-analysis`), but two new problems appear.

**a. `search_filings` crashed on its own filter.**

```
Vector retrieval failed during search_company_filings: 2 validation errors for MatchValue
  value: Field required  (input {'any': ['Annual_Report']})
  any:   Extra inputs are not permitted
  at src/services/vector_service.py:80  match=MatchValue(any=filing_types)
```

`qdrant-client` **1.20.0** has `MatchValue(value=...)` only; the multi-value
matcher is `MatchAny(any=[...])`. `MatchValue(any=...)` raises a pydantic
`ValidationError`, which the service catches and returns as `[]`. So the
sub-agent was told "no relevant excerpts were found" when the filter had never
been built.

**b. The sub-agent then answered from the seeded demo tables.**

It reported Revenue ₹12,000 Cr, net profit ₹4,250 Cr, 12% growth, ROE 12.8%,
ROCE 10.2%, D/E 0.45, PE 28.5, current ratio 1.2, interest coverage 8.5 —
every value matches `SAMPLE_RATIOS["RELIANCE"]` in `scripts/seed_db.py`, where
revenue is literally `revenue_growth_yoy * 100000`. The filing says 20% to
₹80,000 Cr. The demo corpus contradicted itself.

### 14.2 Fixes

- `src/services/vector_service.py`
  - `MatchValue(any=...)` → `MatchAny(any=...)`.
  - new `normalise_filing_types()`: lowercases, converts spaces/hyphens to
    underscores, deduplicates, and drops empties. Payloads store
    `annual_report`; the tool description and the model both used
    `Annual_Report`, and Qdrant matching is exact.
  - an empty normalised list no longer produces a match-nothing filter.
- `src/agents/tools/vector_search.py` — docstring now shows snake_case.
- `src/agents/prompts/company.py` — new "Source conflicts" section: quote the
  filing verbatim for filing questions, report both numbers when the structured
  tables disagree, name each source, never average, and say explicitly when
  `search_filings` returns nothing.
- `scripts/seed_db.py` — RELIANCE demo figures aligned with the e2e filing
  (`revenue_growth_yoy` 0.20, `revenue_cr` 80000, `net_profit_cr` 6800).
  Other tickers are untouched: the new keys are optional overrides.
- `scripts/align_reliance_demo.py` (new) — `seed_db.py` skips a non-empty
  database, so existing installs need an in-place update. Idempotent,
  `--dry-run` supported.

### 14.3 Tests

Five new cases in `tests/services/test_vector_service_errors.py`: `MatchAny` is
used for filing types, casing/separators are normalised, empty and
all-whitespace lists add no condition, and normalisation deduplicates.

Suite is now **94 passed**.

---

## 15. Session 10 — structured citations

### 15.1 G2 passes

`outputs/test_reliance_hdfc_working.txt`:

- Reliance: "20% increase… ₹80,000 Cr… retail and Jio", 14.9 s, 4354 tokens.
- HDFC Bank (no filing indexed): refuses FY24, reports the latest available
  figure and says it is not FY24. No invented number.

Both correct. The remaining known gap was `sources: 0`.

### 15.2 Why it was empty

`QueryResponse.sources` existed but `ChatService.process_query` never returned
it. Worse, the obvious fix does not work: the orchestrator's message list
contains only the `task` tool's text, not the sub-agent's `search_filings`
`ToolMessage`. Walking `result["messages"]` finds nothing.

### 15.3 `src/services/citation_collector.py` (new)

A `ContextVar` holding a list. The retrieval tools append to it; the chat
service reads it after the agent returns.

- `start_collection()` / `stop_collection(token)` scope it to one request.
- `record(hits, kind)` normalises hits, deduplicates by fingerprint
  (`type|filing_id|page_number|section|text`), skips `{"error": ...}` entries,
  truncates text to 400 chars, and caps at 20 sources.
- No-op outside a collection, so scripts and direct tool use are unaffected.

Propagation was verified before relying on it: a scripted chat model calling a
tool through `create_deep_agent` with a sub-agent appends to the list set by
the caller. LangGraph runs each step with `context.run(...)`, which copies the
*binding*; the list object is shared, so appends are visible to the caller.

### 15.4 Wiring

- `src/agents/tools/vector_search.py` — `search_filings` records
  `kind="filing"`; `search_user_upload` records `kind="upload"`.
- `src/domains/chat/service.py` — starts the collection before `agent.invoke`,
  stops it in a `finally`, and returns `sources` in the response dict.
  `QueryResponse` already declared the field.
- `scripts/g2_trace.py` — prints the collected sources, so the trace shows the
  citations without going through the API.

### 15.5 Tests

- `tests/services/test_citation_collector.py` (7): no-op outside a collection,
  normalisation and truncation, dedupe, error entries skipped, cap, reset,
  upload typing.
- `tests/agents/tools/test_vector_search_citations.py` (3): the tool records a
  citation, still works with no collection, and records nothing for an empty
  result.
- `tests/domains/chat/test_chat_sources.py` (5): `process_query` returns the
  collected sources; an empty turn returns `[]`; two turns do not share
  sources; the assistant message is persisted with its token count; the
  collector is reset even when the agent raises. Uses a stub DB and a fake
  agent, so it stays offline.

Suite is now **109 passed**.

---

## 16. Session 11 — one answer, two periods, two numbers

### 16.1 Evidence

`outputs/test_source_bug_correction_1.txt`. `sources: 3` is correct (type,
company, page, section, filing_date all present). The answer is not:

```
Revenue Growth: 20% increase ... for the fiscal year ending December 31, 2025
...
Financial Ratios ... based on the latest annual report:
  Revenue Growth Year-over-Year (YoY): 12%
```

So the same answer says 20% and 12%, claims both come from the annual report,
and dates it 31 December when the filing is dated 31 March.

### 16.2 Causes — all demo data, not the model

1. **Stale Redis entry.** `RatiosService` caches the payload under
   `ratios:<company_id>:latest` with `CacheTTL.RATIOS` (6 hours).
   `align_reliance_demo.py` updated Postgres but did not clear Redis. A server
   that had already answered once kept serving 12% after the rows were fixed.
2. **Two periods.** `seed_db.py` wrote `period_end=2025-12-31, quarter=4` for
   the ratio and statement rows; the indexed filing is `2025-03-31`. The model
   read `period_end` from the ratio payload and rendered it as a fiscal year
   end. Not a hallucinated date — the wrong source's date.
3. **The filing disagreed with its own metadata.** The text said "Annual
   Report 2023", `live_g1.py` stamped `filing_date=2025-03-31`, and
   `live_g1.py` defaulted the year to `today.year - 1`, so the metadata would
   change again next January.

### 16.3 Fixes

- `src/services/cache_service.py` — `delete_prefix(namespace, prefix)`, a
  scoped alternative to `flush_namespace`, which would drop every company's
  cache.
- `src/demo_corpus.py` (new) — `DEMO_FISCAL_YEAR`, `DEMO_PERIOD_START`,
  `DEMO_PERIOD_END`. Imported by `seed_db.py`, `live_g1.py`,
  `align_reliance_demo.py` and `test_e2e_full_flow.py` so the three cannot
  drift.
- `scripts/seed_db.py` — rows dated FY2025 (2024-04-01 .. 2025-03-31,
  `quarter=None`) instead of 2025-12-31 / Q4.
- `scripts/align_reliance_demo.py` — re-dates existing rows, commits, clears
  `ratios:<id>:*` and `financials:<id>:*`, then reads the row back and prints
  the effective values. `--force` overrides the legacy-period gate.
- `scripts/live_g1.py` — `_resolve_year()` defaults to `DEMO_FISCAL_YEAR`, not
  `today.year - 1`; `--replace` deletes the company's existing points before
  loading, because editing a filing changes its sha256 and therefore its
  filing row and point ids.
- `uploads/filings/reliance_annual_report_e2e.txt` — "Annual Report 2025",
  plus an explicit "For the year ended 31 March 2025" line so the period is
  quotable. `test_e2e_full_flow.py` regenerates the same text.
- `src/agents/prompts/company.py` — new "Periods and provenance" section:
  every figure carries a period from a tool result; never state a period that
  is not in a tool result; the structured ratio table is not "from the annual
  report" and carries its own `period_end`; when the periods differ, say so.
  "Source conflicts" now forbids repeating the structured figure in the same
  sentence as the filing figure as though they agreed.

### 16.4 Tests

- `tests/services/test_cache_prefix.py` (6): prefix scoping, namespace
  isolation, no matches, empty prefix, no Redis, backend error.
- `tests/scripts/test_demo_corpus.py` (7): fiscal-year shape, filing year ==
  metadata year, explicit period line, seed/align/live_g1 all use the shared
  constants, seeded RELIANCE figures match the filing text.
- `tests/agents/test_company_prompt_provenance.py` (4): prompt invariants.

Suite is now **126 passed**.

---

## 17. Session 12 — page-level citations in the answer

### 17.1 Evidence

`outputs/test_cache_expiryfix.txt`. The answer is now consistent and correct:

- "for the year ended March 31, 2025", 20%, ₹80,000 Cr;
- no 12% and no ratio table attributed to the filing;
- `sources: 3`, all `page_number=1`, `filing_date=2025-03-31`, new
  `filing_id` from the `--replace` re-index (145854c5-…).

One gap remains: `answer mentions a page: False`. The prose says "in the latest
annual report" and never names a page, although every retrieved hit carries
`page_number`. The paper claims page-level citations, so the JSON alone is not
the claim.

### 17.2 Fix

`src/domains/chat/citations.py` (new):

- `mentions_page()` — matches `page 1`, `pages 2-3`, `p. 4`, `pp. 5-6`;
  deliberately not "on the next page".
- `_source_lines()` — one line per distinct `(type, page)`, ordered by page,
  with section (underscores humanised) and filing date.
- `ensure_page_citations(answer, sources)` — appends a `**Sources**` footer
  only when the prose has no page reference and the turn retrieved a page.

`ChatService.process_query` applies it to the final text before persisting, so
the stored message and the API response agree.

`prompts/company.py` now asks for `(page N)` after each filing-derived
statement, so the footer is a fallback, not the normal path.

### 17.3 Tests

- `tests/domains/chat/test_citations.py` (16): page-reference detection and
  non-citations, no-op when the prose cites, footer contents, dedupe and
  ordering, hits without a page, no sources, upload labelling, empty answer.
- `tests/domains/chat/test_chat_sources.py` (+2): the service appends the
  footer; an answer that already cites a page is not duplicated.
- `tests/agents/test_company_prompt_provenance.py` (+1): the `(page N)` rule.

Suite is now **145 passed**.

---

## 18. Session 13 — the 575-second test suite

### 18.1 Evidence

`outputs/pytest_durations_output.txt`:

```
145 passed, 19 warnings in 574.80s (0:09:34)

216.07s  test_compare_api_exact_contract_and_clear_winner
183.91s  test_compare_api_split_verdict
170.97s  test_compare_api_works_without_query
  0.93s  test_same_chunks_get_same_point_ids
```

Three tests, 571 s of 575 s. Every other test is under a second. The suite is
4.4 s in the sandbox, so this is not machine speed.

### 18.2 Cause

`CompareService._generate_local_summary` built `ChatOllama` directly:

```python
llm = ChatOllama(model=settings.ollama_model, base_url=..., client_kwargs={"timeout": settings.ollama_timeout})
```

It ignored `LLM_PROVIDER`. The owner's `.env` is now `LLM_PROVIDER=openai`,
but `/compare` still waited on a local Ollama model, generated for about three
minutes, and only then returned (or fell back). The three integration tests
call the route, so they paid that cost each, despite `conftest.py` promising an
offline suite. They assert nothing about the generated text.

### 18.3 Fixes

- `src/domains/compare/service.py` — `_generate_local_summary` calls
  `get_llm(temperature=0.2)`, which honours the configured provider and its
  timeout (`ollama_timeout` for Ollama). A provider error or empty output still
  returns the deterministic fallback. The unused `get_settings` import is gone.
- `tests/domains/compare/test_compare_routes_integration.py` — `_make_client`
  stubs `_generate_local_summary`, keeping the contract tests offline.
- `HOST_RUNBOOK.md` §5 — expected `148 passed in about 5 seconds`, plus a note
  that anything over ~30 s means a test reached the network or a model.

### 18.4 Result

The three tests went from 216.07 s / 183.91 s / 170.97 s to
0.03 s / 0.02 s / 0.02 s. Full suite: **148 passed in 4.4 s**.

### 18.5 Tests

`tests/domains/compare/test_compare_summary.py` (3): the summary uses
`get_llm` and passes the company names in the prompt; a provider error returns
the deterministic fallback; empty model output returns the fallback.

---

## 19. Session 14 — section headings were fragmenting the corpus

### 19.1 Evidence

`outputs/testing_embedding_time.txt` (HUL FY2025, 236 pages):

```
pages=236 chunks=876 extract+chunk=65.2s
embed sample: 60 chunks in 87.6s  (1.459s/chunk)
projected full corpus (6744 chunks): 164 min
```

Two things were wrong. The projection assumed 6,744 chunks, but one 236-page
filing alone produced 876, which extrapolates to ~13,000 for the corpus. And
the average chunk was 318 words against a 512-word target.

Cause: `SemanticChunker._chunk_words` treated **every** regex match of a
section name as a boundary and restarted the chunk stride there.
`Financial Statements` occurs 219 times in that filing, so the document was cut
at 219 points, every tail became a short chunk, and 562 of 876 chunks (64%)
were labelled `financial_statements` — including the MD&A.

### 19.2 Fix

- `src/etl/text_processor.py` — chunks are cut at a fixed stride over the whole
  document; headings are labels only. A known heading maps to the paper's
  canonical name, other headings are slugified, pages before the first heading
  are `general`, and the label carries forward. Documents without font
  information fall back to the first mention of each pattern (≤13 boundaries).
- `src/etl/document_processor.py` — `_page_headings()` reads `page.chars` and
  accepts a line as a heading when it is ≥1.4× the body font size, 2–12 words,
  under 20% digits. Wrapped headings are merged so
  "Report of Board of Directors and" + "Management Discussion and Analysis"
  becomes one heading and matches the canonical name.
- `src/etl/transform_task.py` — passes `headings` through to the chunker.

### 19.3 Result on the same file

```
pages=236 chunks=560 extract=66.2s chunk=0.4s
avg chunk words: 511.8
sections: business_responsibility_and_sustainability_report_section_c 64,
          corporate_governance 58, financial_review 29,
          independent_auditors_report 21,
          management_discussion_and_analysis 18, ...
```

876 → 560 chunks, 318 → 511.8 words per chunk, chunking 2.4 s → 0.4 s. At the
measured 1.459 s/chunk, the corpus drops from ~13,000 chunks (~5.3 h) to
~8,200 (~3.3 h) before extraction.

### 19.4 Consequences

- The demo filing is one chunk now, so `sources` falls from 3 to 1. It must be
  re-indexed with `live_g1.py --replace` because chunk ids changed.
- `HOST_RUNBOOK.md` updated: G1 smoke 1 chunk/1 point, live text filing
  1 chunk/1 point, `163 passed`, and a re-index note before G2.
- `tests/etl/test_transform_task.py` updated: a short document is one chunk
  spanning both pages, not two fragments.

### 19.5 Tests

`tests/etl/test_chunk_sections.py` (15): font-size heading detection, wrapped
headings, numeric rows, single-word lines, pages without characters, repeated
mentions not multiplying chunks, at most one label change per heading, labels
from the page, canonical names, in-text mentions losing to the page heading,
`general` before the first heading, the text fallback, and a single chunk that
contains its first heading.

Suite: **163 passed**.

---

## 20. Session 15 — G1 shows sources; pytest is warning-free

### 20.1 Why `sources` was missing

`scripts/live_g1.py` never printed a sources list. It printed chunk count,
point count and one sample payload, then `G1 LIVE PASS`. The re-index output in
`outputs/test_rechunking_size_drop_sources.txt` therefore could not show the
3 → 1 drop, because there was no `sources` line to compare.

`live_g1.py` now calls `VectorService.search_company_filings` with a question
about the filing — the same call `search_filings` makes — and prints
`sources: N` plus page, section and score per hit. Zero hits prints a warning
(the points exist but `/chat/query` would cite nothing). The gate itself is
unchanged.

### 20.2 Warnings

23 warnings → 0.

- `fitz` FutureWarning: `import fitz` → `import pymupdf as fitz` in
  `src/services/document_processor.py`, `src/agents/tools/document.py`,
  `scripts/run_agent.py`. `requirements.txt`: `PyMuPDF>=1.24.0`.
- PyPDF2 DeprecationWarning: the import in `src/etl/document_processor.py` was
  unused. Removed it and the `PyPDF2` requirement.
- SQLAlchemy `datetime.utcnow()` DeprecationWarning (4 warnings): new
  `src/utils/time.py` with `utcnow()` / `utcnow_iso()` returning naive UTC,
  identical to the old value. Replaced all 68 call sites across 14 modules
  (models, ETL, news, compare, market data, users, companies, timeline).
- langsmith 0.16 `asyncio.iscoroutinefunction` DeprecationWarning (17):
  third-party, no fixed release available offline. Filtered by the exact
  message in `backend-ai/pytest.ini` and a new repo-root `pytest.ini`, so both
  `pytest` invocations are quiet.

Also: `test_e2e_full_flow.py` and `test_rag_pipeline.py` are scripts, not test
modules, and execute the stack at import. They are now in `collect_ignore`;
running plain `pytest` from the repo root no longer aborts on a missing
Postgres.

### 20.3 Tests

- `tests/utils/test_time.py` (3): naive UTC, ISO round-trip, and the models'
  defaults point at the helper rather than `datetime.utcnow`.
- `tests/scripts/test_live_g1.py` (+1): `_retrieval_sources` passes the company,
  filing type and limit to the same service the agent uses.

Suite: **167 passed, 0 warnings** (`pytest tests` from `backend-ai`);
**172 passed, 0 warnings** for the owner's root-level run.
