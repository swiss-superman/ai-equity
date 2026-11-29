# CHANGES — bug-fix batch (G0/G1)

Scope: make the existing project import, run its test suite, and index a filing
without silent corruption. No features were added. Paid-provider code was not
touched.

Offline verification in this sandbox:

```
$ python -m pytest tests -q
54 passed, 18 warnings in 3.20s

$ python -c "import src.main"
src.main ok

$ python scripts/g1_smoke.py
chunks 4 / dim 768 / points 4 -> 4 (second run, no duplication)
G1 PASS
```

---

## Behaviour fixes

### B1 — `get_latest_financials` used an undefined name

`src/agents/tools/financial.py`

`service.get_latest_financials(...)` referenced `service`, which was never
assigned in that function, so every call raised `NameError` and returned the
generic error string. Added `service = FinancialService(db)` before the call,
matching `calculate_ratios`.

### B2 — `VectorService` hid every failure

`src/services/vector_service.py`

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

`src/etl/load_task.py`

- Qdrant point ids were `uuid4()`, so every re-index appended a new copy of
  every chunk. Added `_point_id()`: a `uuid5` over
  `filing_id (or document_id/company_id) : chunk_id : start_position`.
  `start_position` is included because `chunk_id` is a hash of chunk text, so
  two identical chunks in one filing would otherwise collide.
- Chunks skipped for a missing embedding are counted and logged.
- An upsert failure now re-raises instead of returning `0`, so a partial index
  cannot be reported as success.

### B4 — Duplicate method definition

`src/etl/embedding_generator.py`

`generate_document_embeddings` was defined twice with identical bodies; the
second silently shadowed the first. Removed the duplicate. Hygiene only — no
behaviour change.

### B6 — CI imported a module that does not exist

`.github/workflows/backend.yml`

The smoke step imported `src.integrations.market_data.routes.ALL_EXTERNAL_ROUTERS`.
Replaced with `create_app()` from `src.app.factory`, which actually exists and
exercises route registration.

---

## Test-infrastructure fixes

### `pytest.ini` (new)

`pythonpath = .`, `testpaths = tests`, `addopts = -q`, so `pytest` runs from
`backend-ai/` without `PYTHONPATH` gymnastics.

### `conftest.py` (new)

Forces `APP_ENV=test` and local providers, and clears the `get_settings()`
cache after each test so per-test env overrides do not leak.

### `tests/app/test_routers_registration.py`

FastAPI 0.165 / Starlette 1.10 exposes included routers as `_IncludedRouter`
proxy objects, so `route.path` raised `AttributeError`. The test now reads
`app.openapi()["paths"]`, which is the stable public view (36 paths).

### `tests/domains/compare/test_compare_routes_integration.py`

The response schema gained `local_summary` (`src/schemas/comparison_schema.py`)
but the expected-key set was not updated. Added the key.

### New regression tests

| File | Covers |
|---|---|
| `tests/agents/tools/test_financial_tool.py` | B1: service is constructed, called with the resolved UUID, DB closed; empty result reported as an error |
| `tests/services/test_vector_service_errors.py` | B2: raises in experiment mode on embedder failure / zero vector / Qdrant failure; still degrades in development; `health_check` flags a zero vector |
| `tests/etl/test_load_task_ids.py` | B3: stable ids across runs, distinct ids across filings, identical text at different positions stays distinct, upsert failure propagates |
| `tests/etl/test_embedding_generator.py` | B4: exactly one `generate_document_embeddings` definition |

### `scripts/g1_smoke.py` (new)

Offline end-to-end check of the ETL path: text filing → clean → chunk →
deterministic 768-d embeddings → in-memory Qdrant → load twice. Asserts
non-zero embeddings, point count == chunk count, and no growth on the second
load.

---

## Dependency declarations

`requirements.txt` — added, declared only (not installed by the agent):

```
ollama, tiktoken, transformers, rank_bm25, numpy, scipy, pandas, PyPDF2
```

These are imported by the code (`ollama` in `embedding_generator.py`, `pandas`
and `PyPDF2` in `document_processor.py`) but were absent from the file, so a
clean `pip install -r requirements.txt` could not import the ETL package.

---

## Stage 3 — page provenance and payload indexes

Scope: make a retrieved chunk identifiable ("this sentence is on page 12 of the
TCS FY24 annual report") and make the metadata filters the retrieval layer
already uses actually indexed. No retrieval logic changed; chunk size and
overlap are still 512 words / 50.

### Page numbers survive PDF parsing

`src/etl/document_processor.py`

- Added `extract_pages_from_pdf()` returning `[{page_number, text}]` (1-based),
  including the markdown table extraction that used to be inlined.
- `extract_text_from_pdf()` is now a join over the same pages, so there is one
  extraction path instead of two.
- `process_document()` returns `{"text", "pages", "file_type"}`. `text` is
  unchanged for existing callers; `pages` is new.
- PPTX now yields one "page" per slide (`extract_pages_from_pptx`); DOCX and
  TXT yield a single page. Empty pages are dropped rather than stored as
  blanks.

### The chunker can carry page numbers

`src/etl/text_processor.py`

- New `chunk_pages(pages, **metadata)`. Words are flattened across pages so a
  chunk can still span a boundary, but each chunk records `page_number` (where
  it starts) and `page_end` (where it ends). That is what a citation needs.
- `chunk_text()` keeps its old behaviour and emits no page keys.
- Section detection was reimplemented over word indices instead of character
  slices; `start_position` is now global across the document instead of
  restarting inside each section, so it is unique and stable — which is what
  the Qdrant point id relies on.
- Fixed a latent hang: `overlap >= chunk_size` made `start` not advance. The
  step is now `max(chunk_size - overlap, 1)`.

### Transform task

`src/etl/transform_task.py`

- Uses `chunk_pages` when the extractor provides pages, falling back to a
  single page.
- `process_filing` returned `[]` on extraction failure but a dict on success.
  Every caller does `result.get(...)`, so a failed filing would have raised
  `AttributeError` and been logged as an unexpected error. It now always
  returns `{"chunks": [], "enrichment": {}}`.
- Adds `has_red_flag` to chunk metadata from the enrichment result, so
  "show me filings with governance red flags" is a payload filter.

`src/etl/tasks.py` — the filing metadata now includes `company` (name, looked
up once) and `year` (from `filing_date`), both of which are indexed and used by
the agent's filters.

### Payload indexes

`src/etl/load_task.py`

- `_ensure_payload_indexes()` creates keyword indexes on `company_id`,
  `company`, `filing_id`, `filing_type`, `section`, integer indexes on `year`
  and `page_number`, and a bool index on `has_red_flag`.
- Indexes are created for an existing collection too, not only on first
  creation. An "already exists" error is logged at debug level and does not
  abort the load.

### Related duplicate-index fix (uploads)

`src/services/document_processor.py` — user-upload points used `uuid4()`, the
same bug as B3. Re-uploading a file appended a second copy. Now
`uuid5(upload_id : chunk_index)`.

### Retrieval output

`src/services/vector_service.py` — `search_company_filings` results now also
carry `company`, `section`, and `page_end`, so the agent can render a citation
without a second lookup.

### Housekeeping

`.gitignore` — added `backend-ai/outputs/` so test logs and run artifacts are
not committed.

`backend-ai/scripts/live_g1.py` (new) — live counterpart to `g1_smoke.py`.
Resolves a real company and filing row, runs the page-aware ETL, loads twice,
and asserts the point count is stable. Replaces the earlier heredoc, which used
`chunk_text` (no page numbers) and a placeholder company id.

### Tests added (15 new, 54 total)

| File | Covers |
|---|---|
| `tests/etl/test_page_metadata.py` | page numbers from TXT and (mocked) PDF, table text preserved, empty pages dropped, chunk page spans, sections preserved, `chunk_text` stays page-free, overlap hang guard, global `start_position` |
| `tests/etl/test_payload_indexes.py` | all eight indexes created on a new and an existing collection; one failing index does not abort |
| `tests/etl/test_transform_task.py` | pages and `has_red_flag` reach chunks, failure returns a dict, missing pages fall back to page 1 |

Offline check on the real paper PDF: 25 pages extracted, 20 chunks, page
numbers 1–24, 18 chunks span a boundary. That is expected at 512 words per
chunk on ~360-word pages.

---

## deepagents 0.7 compatibility

`requirements.txt` allowed any `deepagents>=0.4.12`; the environment resolved to
0.7.42, where `create_deep_agent(backend=...)` requires an **instance**, not a
factory. Every `/chat/query` failed with:

```
backend must be an initialized backend instance. Backend factories were
removed in deepagents 0.7
```

`src/agents/memory.py` was rewritten for the 0.7 API:

- `make_backend()` returns `CompositeBackend(default=StateBackend(),
  routes={"/memories/": StoreBackend(namespace=("memories"), store=store),
  "/skills/": StoreBackend(namespace=("skills"), store=store)})`.
- `_seed_skills()` writes to the `("skills",)` namespace with mount-relative
  keys (`/<name>/SKILL.md`), because composite mounts strip their prefix.
- `get_memory_config()` passes the instance, not the callable.

`requirements.txt` now pins `deepagents>=0.7.0,<0.8.0`.

Verified offline: `build_research_agent()` returns a `CompiledStateGraph`, and
all three seeded skills read back through the backend. Three tests added in
`tests/agents/test_memory_backend.py`.

`scripts/live_g1.py` also commits the `Filing` row before indexing now; a crash
between `flush()` and `commit()` used to roll back the row while its vectors
were already written, which made later deletes by filing id miss.

---

## Bounded local-LLM calls

A G2 request timed out at 900 s with the server still running. Two causes were
possible and both were unguarded:

- `ollama.Client` defaults to `timeout=None`, so one stalled generation hangs
  the request (and the uvicorn worker) forever;
- `agent.invoke` used LangGraph's implicit recursion limit of 25, invisible and
  unconfigurable.

Changes (additive; no provider was removed):

- `src/config.py`: `ollama_timeout` (default 600 s) and
  `agent_recursion_limit` (default 25 — the previous implicit value).
- `src/llm/__init__.py` and `src/domains/compare/service.py`: pass
  `client_kwargs={"timeout": ...}` / `async_client_kwargs` to `ChatOllama`.
- `src/domains/chat/service.py`: `_agent_config()` now supplies
  `recursion_limit` from settings.
- `scripts/g2_diagnose.py` (new): times config, Ollama, embeddings, retrieval,
  one chat completion, and the full agent, each with a hard cap.

The most likely cause is model choice, not code: `deepseek-r1:8b` is a
reasoning model, emits long `think` blocks, and the deep agent makes several
calls per turn. `HOST_RUNBOOK.md` §7 documents switching to a tool-capable
instruct model (`qwen2.5:7b-instruct`, `llama3.1:8b`) and keeping R1 as a
comparison row.

Tests: `tests/test_llm_timeout.py`, `tests/domains/chat/test_agent_config.py`.
Suite is now **65 passed**.

---

## Hosted chat model (OpenAI)

The local gate could not finish a turn inside 900 s, so the chat model is
switched to `gpt-4o-mini` via `.env`. Embeddings stay on local Ollama
(`nomic-embed-text`, 768 dim), so the Qdrant collection and all existing points
are unaffected — no re-index.

- `src/agents/orchestrator.py`: `_get_model_kwargs()` builds an explicit
  `ChatOpenAI(model=..., api_key=s.openai_api_key, temperature=...)` for
  `llm_provider == "openai"`, matching the DeepSeek and Groq branches. The
  `"openai:model"` string path remains the fallback for Ollama.
- `scripts/g2_diagnose.py`: stage B is now "provider" — it probes
  `/api/tags` only for Ollama and otherwise checks the hosted key. Stage C
  skips the Ollama embedding probe when embeddings are hosted. Stage A prints
  key presence (never the value) and the recursion limit.
- `.env`: `LLM_PROVIDER=openai`, `LLM_MODEL=gpt-4o-mini`,
  `OPENAI_MODEL=gpt-4o-mini`, `OPENAI_API_KEY=` (owner fills it in). The
  Ollama pair sits commented underneath for a one-line rollback.

Four tests in `tests/agents/test_orchestrator_provider.py`. Suite: **69 passed**.

The zero-cost property now belongs to the `ollama` configuration; every
recorded result must state its provider and model.

## G2 trace

`scripts/g2_trace.py` prints every agent step — tool calls with their
arguments and each tool's result — because the final answer alone cannot
distinguish "retrieval returned nothing" from "the model ignored what it got".
`--no-agent` runs retrieval only, at no model cost.

## G2 routing fix

The trace showed retrieval working (3 hits, top score 0.78) but the orchestrator
sending the question to `doc-insight`:

```
[02] ai   -> tool_call resolve_company {"name_or_ticker": "Reliance Industries"}
[03] tool {"company_id": "f392750f-...", "ticker_nse": "RELIANCE"}
[04] ai   -> tool_call task {"subagent_type": "doc-insight", ...}
[05] tool "I currently do not have access to the latest annual report..."
```

`doc-insight` needs an upload, a path, or a URL; with none of those it could
only ask the user to upload. Its description also advertised "annual report",
which is what attracted the router.

Four changes, all additive:

1. `src/agents/subagents/doc_insight.py` — the description no longer advertises
   itself by document type, and says explicitly not to use it for published
   filings.
2. `src/agents/subagents/company.py` — says it owns annual-report and
   quarterly-results questions because those documents are already indexed.
3. `src/agents/prompts/orchestrator.py` — new "Indexed filings vs. uploads"
   section, `upload_id=none` rule, and "always include the resolved UUID in the
   `task` description".
4. `src/agents/subagents/__init__.py` + `src/agents/orchestrator.py` +
   `src/domains/chat/service.py` — `doc-insight` is mounted only when a document
   is in scope (`upload_id`, an http(s) URL, or a `.pdf/.pptx/.ppt/.docx/.xlsx/.txt`
   reference). Without one it cannot do anything, so removing the branch is
   deterministic rather than a prompt hope. `build_research_agent()` keeps its
   default (`include_doc_insight=True`); the two variants are cached separately.

`ChatService._build_user_message` now always emits `upload_id=`, as `none` when
absent, so the rule has something to key on.

Tests: `tests/agents/test_doc_insight_scope.py`,
`tests/agents/test_routing_prompts.py`, and the context-line cases in
`tests/domains/chat/test_agent_config.py`. Suite: **89 passed**.

## Filing-type filter and demo-data conflict

With routing fixed, `search_filings` crashed on its own filter:

```
2 validation errors for MatchValue
  value: Field required  (input {'any': ['Annual_Report']})
  any:   Extra inputs are not permitted
```

`qdrant-client` 1.20 has `MatchValue(value=...)` only; the multi-value matcher
is `MatchAny(any=[...])`. The `ValidationError` was caught and returned as an
empty result, so the sub-agent was told "no relevant excerpts" and answered
from the seeded demo tables instead (₹12,000 Cr / 12%, which is
`revenue_growth_yoy * 100000` in `seed_db.py`) rather than from the filing
(₹80,000 Cr / 20%).

- `vector_service.py`: `MatchAny`, plus `normalise_filing_types()` because the
  payload stores `annual_report` while the tool description and the model used
  `Annual_Report`.
- `prompts/company.py`: "Source conflicts" — quote the filing for filing
  questions, report both numbers when sources disagree, name each source.
- `seed_db.py`: RELIANCE demo figures aligned with the e2e filing (optional
  `revenue_cr` / `net_profit_cr` overrides; other tickers unchanged).
- `scripts/align_reliance_demo.py` (new): `seed_db.py` skips a non-empty
  database, so existing installs need an in-place, idempotent update.

Five new tests in `tests/services/test_vector_service_errors.py`. Suite:
**94 passed**.

---

## Structured citations

`QueryResponse.sources` was always `[]`. Walking the orchestrator's messages
cannot fix it: the parent graph only receives the `task` tool's text, never the
sub-agent's `search_filings` `ToolMessage`.

`src/services/citation_collector.py` (new) is a request-scoped `ContextVar`
holding the hits. The retrieval tools record into it; `ChatService` reads it
after `agent.invoke` and returns it as `sources`.

- `search_filings` → `type="filing"`; `search_user_upload` → `type="upload"`.
- Deduplicated by `type|filing_id|page_number|section|text`, error entries
  skipped, text truncated to 400 chars, capped at 20.
- No-op outside a collection, so scripts and direct tool use are unchanged.

Propagation was verified with a scripted model through `create_deep_agent` and
a sub-agent before relying on it: LangGraph's `context.run(...)` copies the
binding, but the list object is shared, so appends are visible to the caller.

`scripts/g2_trace.py` also prints the collected sources.

Fifteen tests added: `tests/services/test_citation_collector.py` (7),
`tests/agents/tools/test_vector_search_citations.py` (3), and
`tests/domains/chat/test_chat_sources.py` (5, covering the service wiring:
sources are returned, empty turns stay empty, turns do not leak into each
other, the assistant message is persisted with its token count, and the
collector is reset even when the agent raises). Suite: **109 passed**.

## One answer, two periods, two numbers

The first working `sources` run still contradicted itself:

```
Revenue Growth: 20% increase ... for the fiscal year ending December 31, 2025
Financial Ratios ... based on the latest annual report:
  Revenue Growth Year-over-Year (YoY): 12%
```

Three separate causes, all in the demo data rather than the model.

1. **Stale Redis entry.** `RatiosService` caches under
   `ratios:<company>:latest` for six hours. `align_reliance_demo.py` updated
   Postgres but never cleared the cache, so a server that had already answered
   once kept serving 12%. `CacheService.delete_prefix(namespace, prefix)` (new)
   scopes the delete to one company; `flush_namespace` would have dropped every
   company's cache.
2. **Two different periods.** The seed dated the ratio and statement rows
   `2025-12-31` (quarter 4) while the filing is `2025-03-31`. The model read
   `period_end` from the ratio row and rendered it as a fiscal year end.
   `src/demo_corpus.py` (new) holds `DEMO_FISCAL_YEAR` / `DEMO_PERIOD_START` /
   `DEMO_PERIOD_END`; `seed_db.py`, `live_g1.py` and `align_reliance_demo.py`
   all import it. `live_g1.py` no longer defaults the year to
   `today.year - 1`, which made the same file produce different metadata every
   January.
3. **The filing's own title disagreed with its metadata** ("Annual Report 2023"
   vs `filing_date=2025-03-31`). The demo text now says 2025 and states the
   period explicitly ("For the year ended 31 March 2025"), so the agent can
   quote it instead of guessing.

`align_reliance_demo.py` now also re-dates the rows, commits, clears the cache,
and reads the row back so the operator sees the value the agent will see.
`live_g1.py --replace` deletes a company's existing points before loading,
because editing the demo file changes its sha256 and therefore its filing row
and point ids.

Prompt (`src/agents/prompts/company.py`), new "Periods and provenance"
section: every figure must carry a period taken from a tool result; never state
a period that is not in a tool result; the structured ratio table is not "from
the annual report" and must be labelled with its own `period_end`; when the two
periods differ, say so.

Tests: `tests/services/test_cache_prefix.py` (6),
`tests/scripts/test_demo_corpus.py` (7), and
`tests/agents/test_company_prompt_provenance.py` (4). Suite: **126 passed**.

## Page-level citations in the answer, not only in the JSON

`sources` was correct but the prose said only "in the latest annual report for
the year ended March 31, 2025" — no page, even though every hit carried
`page_number=1`. The paper claims page-level citations, so `sources` alone is
not enough.

`src/domains/chat/citations.py` (new):

- `mentions_page(text)` matches `page 1`, `pages 2-3`, `p. 4`, `pp. 5-6`, and
  deliberately not "on the next page".
- `ensure_page_citations(answer, sources)` appends a `**Sources**` footer only
  when the prose cites no page and the turn retrieved a page. Lines are
  deduplicated by `(type, page)`, ordered by page, and carry the section and
  filing date from the hit.
- It never rewrites the model's prose, and it is a no-op when the model already
  cited a page or nothing was retrieved.

`prompts/company.py` also asks for `(page N)` after each filing-derived
statement, so the footer is a fallback rather than the usual path.

Tests: `tests/domains/chat/test_citations.py` (16), two service cases in
`tests/domains/chat/test_chat_sources.py`, and one prompt invariant. Suite:
**145 passed**.

## The 575-second test suite

`pytest --durations=15` on the owner's machine: 574.80 s total, of which
571 s was three tests:

```
216.07s  test_compare_api_exact_contract_and_clear_winner
183.91s  test_compare_api_split_verdict
170.97s  test_compare_api_works_without_query
```

Everything else was under a second. Two bugs in one place.

1. `CompareService._generate_local_summary` constructed `ChatOllama` directly
   instead of using `get_llm()`, so it ignored `LLM_PROVIDER`. With the provider
   set to OpenAI, `/compare` still waited on a local Ollama model for up to
   `ollama_timeout` (600 s) before falling back. On the owner's machine the
   model was present, so each request actually generated for ~3 minutes.
2. The three integration tests therefore called a live model, despite
   `conftest.py` promising an offline suite. They asserted nothing about the
   generated text, so the call bought no coverage and made the duration depend
   on whichever model happened to be loaded.

- `src/domains/compare/service.py` — `_generate_local_summary` now calls
  `get_llm(temperature=0.2)`, which honours the configured provider and its
  timeout. Failure and empty output still return the deterministic fallback.
- `tests/domains/compare/test_compare_routes_integration.py` — `_make_client`
  stubs `_generate_local_summary`, so the contract tests stay offline.

Suite locally: **148 passed in 4.4 s**; the three compare tests are now
0.02-0.03 s.

Tests: `tests/domains/compare/test_compare_summary.py` (3) pins the provider
indirection, the fallback on a provider error, and the fallback on empty output.

## Section boundaries no longer fragment chunks

A 236-page HUL annual report produced **876 chunks averaging 318 words**, with
64% of them labelled `financial_statements` — including the MD&A. The paper
targets 512-word chunks, so both the count and the labels were wrong.

Cause: `SemanticChunker._chunk_words` treated every regex match of a section
name as a boundary and restarted the stride at each one. `Financial Statements`
occurs 219 times in that filing, so the document was cut at 219 points and
every tail became a short chunk. A chunk's label was whatever heading matched
last, which is why MD&A text was attributed to the financial statements.

Fix:

- Chunks are cut at a fixed stride over the whole document. Headings no longer
  break them.
- A heading is a *label*, taken from the page's font size
  (`DocumentProcessor._page_headings`): a line at least 1.4× the body size,
  2–12 words, under 20% digits. Wrapped headings are merged. This finds
  "Management Discussion and Analysis" on page 56 of the HUL report, where
  regex matching over the flattened text found only a mid-page mention.
- A known heading maps to the paper's canonical name
  (`management_discussion_and_analysis`); anything else is slugified.
- Pages before the first heading are `general`; the label carries forward
  until the next heading.
- Documents with no font information (txt, docx) fall back to the first
  mention of each pattern, so there are at most 13 boundaries.

Measured on the same file: 876 → **560 chunks**, average 318 → **511.8 words**,
chunking 2.4 s → 0.4 s, and the labels are now the report's own sections
(`business_responsibility_and_sustainability_report`, `corporate_governance`,
`financial_review`, `management_discussion_and_analysis`, …).

Consequences:

- The 72-word demo filing is now one chunk, so `sources` drops from 3 to 1.
  Re-index with `live_g1.py --replace` before G2; the chunk ids changed.
- Extraction is ~10 s slower per 236 pages (66 s), because font information is
  read from the characters pdfplumber already parses.

Tests: `tests/etl/test_chunk_sections.py` (15) covers heading detection,
wrapped headings, numeric rows, repeated mentions, label carry-forward,
canonical names, and the text fallback. `tests/etl/test_transform_task.py`
updated: a short document is one chunk spanning both pages, not two fragments.

Suite: **163 passed**.

---

## G1 prints the `sources` list

`live_g1.py` printed the point count and one sample payload, but never the
retrieval result, so there was no way to see whether a freshly indexed filing
would actually be cited. The re-index output was therefore ambiguous: chunk
counts looked right, and `sources` was simply absent.

It now calls `VectorService.search_company_filings` with a question about the
filing — the same call the agent's `search_filings` tool makes — and prints
`sources: N` plus page, section and score for each hit. A zero prints a warning,
because the points exist but `/chat/query` would cite nothing.

This is a diagnostic, not a new gate: G1 still passes on indexing alone.

## Test warnings are fixed at the source

`pytest` reported 23 warnings. All but one came from this repository:

| Warning | Cause | Fix |
|---|---|---|
| 17 × `asyncio.iscoroutinefunction` deprecated | langsmith 0.16, via langchain | ignored by one message-level filter in both `pytest.ini` files; third-party, no fixed release available offline |
| `fitz` API deprecated | `import fitz` in three modules | `import pymupdf as fitz`; `requirements.txt` now `PyMuPDF>=1.24.0` |
| PyPDF2 deprecated | `PyPDF2` imported but never used in `etl/document_processor.py` | import removed; `PyPDF2` dropped from `requirements.txt` |
| 4 × `datetime.utcnow()` deprecated | SQLAlchemy column defaults | new `src/utils/time.py::utcnow()` returns naive UTC (identical stored values) and is used by all 14 modules that called the deprecated function |

Two files named `test_*.py` (`test_e2e_full_flow.py`, `test_rag_pipeline.py`)
are runnable scripts that execute the whole stack at import time. Collecting
them aborted `pytest` when Postgres was not running; they are now in
`collect_ignore` and still run with `python <file>`.

Suite: **167 passed, 0 warnings**.

---

## Deliberately not changed

| Item | Why |
|---|---|
| Provider selection (`ollama`/`openai`/`deepseek`/`groq`) | Correct; paid providers stay supported and reachable |
| `deepagents` orchestration | Implementation choice, not a bug |
| 512-word / 50-overlap chunking | Design choice; handled later as a paper-claim decision |
| BM25 / reranker / causal engine / GDELT | Out of scope for this batch |
| Token-based chunking (500/100) | Separate decision; changes every stored vector |

---

## Files touched

```
src/agents/tools/financial.py
src/agents/memory.py
src/agents/orchestrator.py
src/agents/prompts/orchestrator.py
src/agents/subagents/__init__.py
src/agents/subagents/company.py
src/agents/subagents/doc_insight.py
src/config.py
src/llm/__init__.py
src/domains/chat/service.py
src/domains/chat/citations.py   (new)
src/domains/compare/service.py
src/services/vector_service.py
src/services/citation_collector.py
src/services/cache_service.py
src/demo_corpus.py              (new)
src/agents/prompts/company.py
src/agents/tools/vector_search.py
src/services/document_processor.py
src/etl/load_task.py
src/etl/embedding_generator.py
src/etl/document_processor.py
src/etl/text_processor.py
src/etl/transform_task.py
src/etl/tasks.py
.github/workflows/backend.yml
.gitignore
requirements.txt
pytest.ini                      (new)
conftest.py                     (new)
tests/app/test_routers_registration.py
tests/domains/compare/test_compare_routes_integration.py
tests/agents/tools/test_financial_tool.py        (new)
tests/services/test_vector_service_errors.py
tests/services/test_citation_collector.py
tests/agents/tools/test_vector_search_citations.py     (new)
tests/domains/chat/test_chat_sources.py                (new)
tests/domains/chat/test_citations.py                   (new)
tests/domains/compare/test_compare_summary.py          (new)
tests/services/test_cache_prefix.py                    (new)
tests/scripts/test_demo_corpus.py                      (new)
tests/agents/test_company_prompt_provenance.py         (new)
tests/etl/test_load_task_ids.py                  (new)
tests/etl/test_embedding_generator.py            (new)
tests/etl/test_page_metadata.py                  (new)
tests/etl/test_chunk_sections.py                 (new)
tests/etl/test_payload_indexes.py                (new)
tests/etl/test_transform_task.py                 (new)
tests/scripts/test_live_g1.py                    (new)
tests/agents/test_memory_backend.py              (new)
tests/test_llm_timeout.py                        (new)
tests/domains/chat/test_agent_config.py          (new)
tests/agents/test_orchestrator_provider.py       (new)
tests/scripts/test_g2_trace.py                   (new)
tests/agents/test_doc_insight_scope.py           (new)
tests/agents/test_routing_prompts.py             (new)
scripts/g1_smoke.py             (new)
scripts/live_g1.py              (new)
scripts/g2_query.py             (new)
scripts/g2_diagnose.py          (new)
scripts/g2_trace.py             (new)
scripts/align_reliance_demo.py  (new)
scripts/seed_db.py
uploads/filings/reliance_annual_report_e2e.txt
test_e2e_full_flow.py
HOST_RUNBOOK.md                 (new)
CHANGES.md                      (new)
```

---

# CHANGES — Phase 2 measurement batch

Scope: make the paper's tables measurable from real runs, without changing the
product's behaviour. Everything here is additive except three documented fixes:
the chunker's section-boundary rule, the `search_filings` type filter, and the
`year` filter. No paid-provider support was removed.

Offline verification:

```
$ python -m pytest --no-header
320 passed
```

(No warnings: `pytest.ini` turns them into errors for the project's own code.)

## Measurement services (new)

| File | What it does |
|---|---|
| `src/services/usage_collector.py` | Per-request token accounting via a `ContextVar` + LangChain callback. Sub-agent calls are included because `deepagents` forwards the parent config. |
| `src/services/tool_collector.py` | Records every tool start, so a turn's route (`task` → `subagent_type`) and its tool arguments are measurable. Arguments are truncated. |
| `src/services/cost_ledger.py` | Append-only JSONL spend ledger with price tables for chat and embedding models, token estimation, and a hard budget check. |
| `src/services/answer_grading.py` | Programmatic grading: Indian/Western number parsing (crore/lakh/million, percent, per-share), page-citation extraction, any-gold-page match, abstention detection. |
| `src/agents/single_agent.py` | The N1 baseline: same model and tools, no orchestrator, no sub-agents. Reuses `COMPANY_ANALYSIS_PROMPT` so only the routing layer differs. |

`QueryResponse` now carries `usage`, `tools`, `route`, and `agent`; the request
accepts `agent=multi|single`. Both default to the existing behaviour.

## Retrieval changes

- `search_company_filings` and the `search_filings` tool accept `year` and
  filter on the filing's fiscal year. FY2025 is passed as `2025`.
- The returned payload includes `year` and `chunk_id`.
- `filing_types` uses `MatchAny` over the normalised list instead of
  `MatchValue(any=...)`, which Qdrant does not support for keyword payloads.
- The company prompt tells the model when to pass `year` and when to omit it.

## Corpus and question scripts (new)

| Script | Purpose |
|---|---|
| `scripts/build_corpus_manifest.py` | Writes `research/corpus_manifest.json`: 14 NSE filings, 7 companies, 5,581 pages, sha256 per file, sector. |
| `scripts/index_corpus.py` | Manifest-driven indexing. `--recreate` drops the collection at the configured dimension; `--only`, `--replace`, `--force`, `--dry-run`, `--budget`. Resumable: skips a filing only when its row and point count both match. Enrichment off, so indexing makes no chat call. |
| `scripts/make_questions.py` | Programmatic gold from each filing's Statement of Profit and Loss, read with `pymupdf` word coordinates: visual lines, year column pairs, declared unit converted to crore. Emits `main`, `period_pairs`, `controls`, `abstention`. No LLM, no Qdrant, no chunk cache. |
| `scripts/experiment.py` | Runs M1 (main+period+controls+abstention), N1, M2 (router-only), M3 (retrieval-only), M4 (faults). Writes `manifest.json`, `turns.jsonl`, `summary.json`; checks the ledger before each call; stops after three consecutive request failures. |
| `scripts/analyse.py` | Computes every table from `turns.jsonl` and the ledger. Writes markdown + CSV. Paired McNemar for N1. |

## Question gold from the statements

The first generator split the cleaned text into sentences and took the number
nearest a metric word. That failed on real filings: the cleaner collapses line
breaks, so two-column statements interleave, and an infographic's "₹1,000 Cr+
annual turnover" became HUL's revenue. The numbers were real; the attribution
was not. That version was discarded before any run.

The generator now reads the statement itself:

- Only a page whose own title is the Statement of Profit and Loss is used.
  Highlights pages and notes repeat the row names with other definitions —
  ONGC's highlights give a gross figure, its statement gives revenue from
  operations.
- Words are grouped into visual lines by y-coordinate; the current/prior
  columns come from the header (`31st March, 2025` / `2024`, or Axis Bank's
  `31-03-2025` / `31-03-2024`). A row's label is the text left of its own
  column pair, so a statement printed beside the balance sheet still matches
  the right row.
- The declared unit is applied: ONGC and Maruti report in ₹ million, so their
  values are divided by ten to reach crore. EPS is unit-free.
- Basic EPS outranks diluted; "basic & diluted" counts as basic.
- A metric stated twice with different values is dropped rather than guessed
  (HUL's FY2026 profit from continuing versus total operations).
- Growth questions are dropped when the later filing's comparative does not
  match the earlier filing's value. HUL's FY2026 revenue comparative is
  restated for the ice-cream demerger, so that pair has two defensible answers
  and is not used.

Measured yield: **58 main** questions (21 growth; 20 of them form 10 period
pairs, which are a grouping rather than extra runs), 10 no-filter controls,
7 abstention (one per company). The ceiling is 70 (7 companies × 2 years × 5
metrics). Twelve are absent for the reasons above: Vodafone Idea reports a
loss in both years (six), HUL FY2026 EPS is stated twice (one), and five FY2026
growth questions have a restated comparative. The runbook and plan state the
measured count; nothing was padded to reach the original 80.

Grading now accepts any page in `gold_pages`, because MD&A pages repeat the
same figure as the statement. The earlier single `page_number` check marked a
correct answer wrong when the model cited the MD&A copy.

## Embedding provider

`EMBEDDING_PROVIDER=openai` with `text-embedding-3-small` at 1536 dimensions.
`OpenAIEmbeddings` is constructed with `dimensions`, `chunk_size=128` and
`max_retries=3`. `EmbeddingGenerationError` is raised on a count mismatch, a
dimension mismatch, or an empty vector, so a silently unembedded chunk cannot
reach Qdrant. `EmbeddingGenerator` batches at 64 and reports progress.

Because the vector size changed, the Qdrant collection must be recreated:

```
python scripts/index_corpus.py --recreate --only HINDUNILVR:FY2025
```

The `ollama` configuration remains the only zero-cost setup; the recorded runs
use `gpt-4o-mini` + `text-embedding-3-small` and are reported as such.

## Files touched

```
src/agents/__init__.py
src/agents/orchestrator.py
src/agents/single_agent.py                    (new)
src/agents/prompts/company.py
src/agents/tools/vector_search.py
src/config.py
src/domains/chat/routes.py
src/domains/chat/service.py
src/etl/embedding_generator.py
src/etl/transform_task.py
src/llm/__init__.py
src/services/answer_grading.py                (new)
src/services/cost_ledger.py                   (new)
src/services/tool_collector.py                (new)
src/services/usage_collector.py               (new)
src/services/vector_service.py
scripts/build_corpus_manifest.py              (new)
scripts/index_corpus.py                       (new)
scripts/make_questions.py                     (new)
scripts/experiment.py                         (new)
scripts/analyse.py                            (new)
tests/services/test_answer_grading.py         (new)
tests/services/test_cost_ledger.py            (new)
tests/services/test_tool_collector.py         (new)
tests/services/test_usage_collector.py        (new)
tests/agents/test_single_agent.py             (new)
tests/scripts/test_make_questions.py          (new)
tests/scripts/test_experiment.py              (new)
tests/scripts/test_analyse.py                 (new)
HOST_RUNBOOK.md
CHANGES.md
.gitignore
```

## Corrections from the first host run

The first full index completed: 13 filings indexed, 1 skipped (the HUL
pre-flight), 9,646 points, 21.0 minutes, **$0.1575** of embedding spend.

Three problems surfaced in the same run:

| Problem | Fix |
|---|---|
| Calibration stopped after three connection failures in 4 ms each. `experiment.py` defaulted to `localhost:8000`, while the runbook starts uvicorn on `8001` (`API_PORT=8001`). | `DEFAULT_API` is now `http://localhost:8001`. |
| M3 printed only a rank, so "the statement page was not retrieved" and "a highlights page with the same figure was retrieved" looked identical. | M3 now records `value_rank` (first hit whose text prints the gold value), `gold_page_in_top`, and `top_pages` with scores, and prints hit@1/5/10 plus the two coverage counts. |
| `gold_display` labelled every money value "crore", including ONGC and Maruti, whose statements print ₹ million (`1,378,462.90 crore` was wrong). | The printed unit comes from the page declaration: million for those two, crore elsewhere. The normalised `gold_value` was already in crore. |

The first M3 pass measured 18/58 at rank ≤ 10. That number is not yet usable as
the retrieval result: the run predates `value_rank`, so it cannot separate a
retrieval miss from a page-attribution miss. Rerun M3 before quoting it.

## Corrections from the first calibration

The calibration reached the API after the port fix and produced ten answers.
Re-grading those ten answers exposed four defects in the grader and the citation
renderer, all fixed here. Re-graded offline, the same ten answers score **9/10**;
the one remaining error is real (Axis Bank total income growth was computed as
8.31% where the filing gives 4.04%).

| Problem | Fix |
|---|---|
| A chunk that spans two pages was cited as `page 492` only. Axis Bank's P&L begins on 492 and its net profit line is on 493, so a correct retrieval was graded as a page miss. | `sources` now render `pages 492–493` when `page_end` differs; the prompt asks for the same form. |
| `page_citations` did not expand a range, so `pages 492–493` still matched only 492. | Ranges are expanded (capped at 20 pages). |
| Basic EPS was quoted as `₹85.28`, `85.28 per share` and bare `85.28`; only the first two parsed as a per-share value. | A per-share gold accepts `inr_per_share`, `inr` and bare numbers, with a 0.01 band. |
| "Net profit decreased by 6%" states −6%, but the parser read +6 and rejected a correct decline. | Percent matching now reads decline/increase words in the preceding 40 characters and tests the signed value. |
| `gpt-4o-mini-2024-07-18` is the alias the API returns; the price table lists `gpt-4o-mini`, so the ledger raised instead of pricing the call. | A dated snapshot falls back to its family price. |
| Reusing a `--run-id` appended to the old `turns.jsonl`; calibration-01 held three refused turns plus ten real ones while its summary said ten. | A non-empty `turns.jsonl` now stops the run and asks for a new id. |

Axis Bank also prints two net profit lines: "Net Profit for the Year"
(₹28,111.74 crore in FY2025) and "Net Profit Attributable to Group"
(₹28,055.11 crore). Both are correct answers to "net profit". The generator now
reads the owners' share from the same statement page and stores both in
`gold_values`; growth questions accept the rate computed from either base. Only
Axis is affected, because every other benchmark company is asked on a standalone
statement, which has no minority interest.

M3 turns now carry a 400-character snippet of each hit, so a depth run
(`m3 --k 50`) can separate a ranking problem from a recall problem without
another index build. `calibration-01` is archived under
`outputs/archive/`; it was run before these fixes and must not be quoted.

## Retrieval rerank and arithmetic (after calibration-02)

M3 at depth 50 (`m3-03`) showed that the problem is ranking, not recall. The
gold statement page was inside the dense top 50 for **36 of 58** questions and
the printed value for **30 of 37**, against **15 of 58** and **22 of 37** inside
the top 10. Reordering the same 50 candidates with BM25 — dense score kept as a
0.2 z-score tie-breaker — lifts the offline top-10 counts to **31 of 58** and
**28 of 37**. No reindex and no second embedding call:
`search_company_filings` now fetches `min(100, max(50, limit * 5))` candidates
and reranks them in `src/services/lexical_rerank.py`. M3-04 is the measured
confirmation, not the offline estimate.

`calibration-02` measured **7/10**. The three misses are not one failure:

| Question | What happened |
|---|---|
| q0009 | The answer writes the right formula with the right numbers, then states 8.32% where the arithmetic is 4.04%. The model cannot be trusted to do arithmetic in prose, so `calculate` is now a tool and the company prompt requires it for growth rates and percentages. |
| q0004 | Uses Axis Bank's standalone total income in millions (1,226,770.40) and labels it consolidated crore. Retrieval and interpretation, not arithmetic. |
| q0008 | Gives the right EPS (78.82) but cites page 561; the value is on page 418. The source list contains 417–418, so retrieval was right and the prose page is wrong. |

## Full-set run and the failures it exposed (after calibration-03)

M3-04 measured the reranked retrieval end to end: **hit@1 9/58, hit@5 32/58,
hit@10 34/58 (58.6%)**, the printed value in the top 10 for **28/37** numeric
questions and the gold statement page for **31/58**, MRR@10 **0.3219**. That is
the offline estimate confirmed, not a new estimate.

`calibration-03` measured **7/10** when it ran. The three misses (q0002, q0006,
q0007) were all the same grader defect: the answers said "crores", the
multiplier pattern matched only "crore", so a correct 28,055.11 or 162,211.95
was read as a bare rupee amount. The pattern now accepts `crores`, `crs`,
`lakhs`, `millions` and the other plurals, and the same ten answers regrade
**10/10**. q0004 and q0009, the two calibration-02 failures, are fixed by the
rerank and the calculator.

`m1-01` completed 75 turns for **$0.3793**; after the plural fix its main set
is **23/52 (44.2%)**, not the 21/52 the run recorded. The misses are not one
failure:

| Pattern | Evidence | Cause |
|---|---|---|
| UltraTech 0/9, Vodafone Idea 0/4 | No `sources` at all; answers quote a quarter ("fiscal year ending December 31, 2025") from `get_latest_financials` | The model passes "UltraTech Cement Ltd"; the DB row is "UltraTech Cement", so the name lookup missed and the FMP fallback registered a second company with no filings. The resolver now strips corporate/exchange suffixes and prefers the row that owns filings. |
| Maruti and ONGC unit errors | "₹1,832,661 crore" for 1,832,661 **million**; "₹15,190.01 crore" for 1,519,001 million | Million-to-crore conversion is not in the prompt. The prompt now states 1 crore = 10 million and forbids relabelling a million figure as crore. |
| Value right, page wrong | HUL q0014 (1.66% vs 1.65%), Maruti q0023 | The answer cites a financial-review or MD&A page instead of the statement page. Retrieval found the figure; the prose citation did not. |
| Wrong row or basis | ONGC q0031/q0036, HUL q0011 | The model reports a segment, a pre-excise figure or a different revenue line. |

`n1-01` is incomplete and must not be quoted: 8 turns returned HTTP 500 from
the single agent, and the run stopped after three consecutive failures. The
cause was LangGraph's recursion cap of 25; the single agent re-searches more
than the multi-agent route. The default is now 50. The partial comparison
(42 paired turns, +21.4 pp, McNemar p=0.0352) is therefore provisional.

`m2-01` measured 100% top-1 agreement for all five variants, but all 30 base
questions are single-company filing questions and all 150 calls routed to
`company-analysis`. It measures stability within one route, not discrimination
between routes; the paper must say so.

The control and abstention sets need to be reported as they behave, not as one
accuracy number:

- **Controls** (year omitted): 1/10 is a coherent single-period answer, 3/10
  match one period but fail the page check, 1/10 matches both periods, 6/10
  match no figure. Six of the ten are the same retrieval failures above.
- **Abstention** (FY2019 absent): 3/7 say they cannot find it and give no
  figure; 3/7 say they cannot find FY2019 but then give the latest figure; 1/7
  answers without abstaining.

`m1-01` and `n1-01` are superseded by `m1-02` and `n1-02`; the ledger stood at
**$0.860668** before those reruns.

## Resolver-confirmation run (m1-02 / n1-02)

`m1-02` measured 75 turns for **$0.424710**; the ledger moved from $0.860668 to
$1.285378. `n1-02` measured 75 turns for **$0.382449**; the ledger ended at
**$1.667827**. The $1.50 warning fired during the run and the run was completed
as instructed; no second pass was started.

| Run | Main correct | Numeric | Page | p50 | USD/query |
|---|---:|---:|---:|---:|---:|
| m1-02 multi | **27/53 (50.9%)** | 71.7% | 54.7% | 17.6 s | $0.005561 |
| n1-02 single | **10/52 (19.2%)** | 73.1% | 23.1% | 9.0 s | $0.004857 |

Paired on the 52 questions both runs measured: **51.9% vs 19.2%, +32.7 pp**,
McNemar exact **p=0.0001** (multi-only 18, single-only 1, both 9, neither 24).
Numeric accuracy is identical (73.1% each); the whole gap is **page-level
grounding**: 55.8% vs 23.1%. Multi-agent costs 3,034 more tokens per turn and
9.7 s more at p50.

The resolver fix worked where it was aimed: UltraTech went 0/9 → 3/10,
Vodafone Idea 0/4 → 2/4. Axis stayed 5/5. The 26 remaining misses are not one
failure; `research/failure_taxonomy_m1-02.md` codes them:

| Bucket | n |
|---|---:|
| Citation only (value right, page wrong) | 10 |
| Consolidated instead of standalone | 4 |
| Wrong line item or calculation | 6 |
| Unit / scale (million vs crore) | 2 |
| Retrieval / abstention failure | 4 |

The largest bucket is provenance, not arithmetic: eleven answers print the
right number, ten of them with only a wrong page (q0028 also mislabels the
crore conversion).

Two behaviours need to be reported as measured, not smoothed:

- **Abstention inverts.** The single agent abstained strictly on **7/7** FY2019
  questions; the multi-agent pipeline on **2/7** (2 say "not found" then give
  the latest figure, 3 answer with the latest figure). The single-agent prompt
  adds an explicit "do not answer from memory" clause that the pipeline prompt
  states only as "never fabricate numbers", so this is a configured difference,
  not proof that one architecture is more honest. It is still a real difference
  between the two systems as run.
- **One question is a reproducible timeout.** q0053 (UltraTech FY2025 profit
  growth) took ~41 s in both runs and returned a 500 in `n1-02`. It is excluded
  from the paired n=52 and reported separately. It needs two figures from the
  same statement and appears to loop when the second is not retrieved.

`m1-02` controls: 2/10 coherent single-period, 3/10 one period only, 2/10 both
periods, 5/10 no figure. Period pairs: 6/10 have both years correct, 4/10 fail
at least one side.

`m2-01` remains a one-route stability result: 100% top-1 agreement across five
variants, all 150 calls routed to `company-analysis`. It does not measure
discrimination between routes.

## Paper draft and evidence export

`paper/manuscript.md` is a from-scratch rewrite, not an edit of
`OriginalPaper.pdf`. It reports only the measured suites, states the provider
and model, scopes the $0 claim to `ollama`, and lists the components that were
cut (human labels, causal engine, GDELT, thematic co-movement, seventh agent).
`paper/tables/` holds the generated tables; `paper/evidence/` holds one CSV per
measured main turn plus the 52 paired ablation rows.

`scripts/export_evidence.py` writes those CSVs from the run records, so the
paper's evidence can be audited without loading the harness.

The planning documents were corrected where they had drifted from the runs:
`research/ResearchPlan.md` now records the paid configuration and the
$1.667827 ledger instead of "no paid API spend"; `research/Phase_2_Plan.md`
records the measured results and the OpenAI embedding model instead of saying
no result exists.

## Final phase: route selection and the abstention 2x2

`paper/evidence/README.md` documents the full provenance chain: the 14 NSE
PDFs and their sha256, `make_questions.py` and the gold rules, the index, every
run with its commit and spend, the grading rules, and the CSV projection. It
also records that the measurement harness did not exist in the original
repository: `experiment.py`, `make_questions.py`, `analyse.py`,
`answer_grading.py`, `single_agent.py` and the ledger were added in `f498b3f`.

Two paid probes were prepared and the owner ran them at `5ebc5af`; the agent
does not make paid calls:

- **Route selection.** `m2 --probe` reads `research/routing_probe.json`
  (18 prompts, 3 per route) and calls the router once per prompt with the
  six-route schema from `get_all_subagents()`. The recorded `m2-01` hard-coded
  five routes and omitted the thematic sub-agent; that run is left as it was.
  Measured: 10/15 in-scope prompts reached the intended route. Company,
  portfolio and news are 3/3; comparison is 0/3 (all to `company-analysis`);
  thematic-discovery is 1/3. The three `doc-insight` prompts are excluded: they
  were sent with `upload_id=none`, which the orchestrator prompt says must not
  go to `doc-insight`. The raw run scores 9/18 because the probe labelled the
  thematic route `thematic`; the registered name is `thematic-discovery`, and
  `r17` reached it. The probe file was corrected after the run and the manifest
  hash records the pre-correction bytes.
- **Abstention 2x2.** `--only-suite abstention` runs just the 7 absent-year
  questions; `--prompt-variant current|strict|weak` travels in the
  `/chat/query` body. The strict sentence is defined once
  (`STRICT_ABSTENTION_LINE`) and used by both prompts, so the 2x2 varies one
  instruction. Measured strict abstention: pipeline 2/7 without the line and
  4/7 with it; single 7/7 with it and 3/4 without (three HTTP 500s at 44-49 s,
  recorded as failures). None of the four pairwise comparisons is significant
  at n=7 (Fisher exact p = 0.59, 0.36, 0.19, 0.24). The inversion is mostly
  architectural, with a two-question prompt component.

Agent caches are keyed by variant (`_agents[(doc_insight, variant)]` in the
orchestrator, `_agents[variant]` in the single agent), so the two conditions
cannot share a compiled graph.

The table bundle now includes `m3-03`, the dense baseline the manuscript quotes
but the previous bundle omitted.

`analyse.py` now branches on the run shape: stability turns (with `variant`)
still produce `<run>_routing` and `<run>_confusion`, while probe turns (with
`probe_id`) produce `<run>_probe` and `<run>_probe_by_route`. Without the
branch, including `m2-02` in `--runs` would have raised `KeyError` on
`question_id`.

Tests: **327 passed**.

## Completing a partially failed abstention cell

`abst-single-weak` lost three of seven turns to HTTP 500. Re-running the whole
cell would pay twice for four answers, so `experiment.py` gained
`--only-ids a0002,a0004,a0006`. It filters the flattened question list after
`--only-suite`, and the ids are recorded in the manifest. `analyse.py` and
`export_evidence.py` now merge a retry into the cell it belongs to: a
successful retry replaces the failed row and a question is never counted
twice, so the cell stays at n=7.

```bash
python scripts/experiment.py n1 --run-id abst-single-weak-retry \
    --only-suite abstention --only-ids a0002,a0004,a0006 \
    --prompt-variant weak --warmup 0
```

The owner ran it at `7e9847b`: a0002 completed (34.3 s, $0.0166) and a0004 and
a0006 failed again at 44–46 s. The 500 was the agent reaching the recursion
limit, not a transport failure. The completed turn says it was "unable to
retrieve" the FY2019 figure and gives no number, which the phrase list did not
recognise. `unable to retrieve` and `unable to locate` were added, and the two
runs were regraded offline into `-regraded` copies (answers unchanged, no model
call). The cell is now 4 strict / 1 hedged / 2 failed, n=7; ledger **$1.751407**.

Tests: **329 passed**.

## Deliberately not changed

| Item | Why |
|---|---|
| 512-word / 50-overlap chunking | Design choice; changing it invalidates the indexed corpus and every measured retrieval number |
| Paid-provider code paths | Stay supported; the zero-cost claim is scoped to `ollama` |
| `ollama` default in `config.py` | The hosted run is an `.env` choice, not a code default |
