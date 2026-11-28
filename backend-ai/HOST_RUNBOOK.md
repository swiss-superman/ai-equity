# HOST_RUNBOOK — what to run on your machine

Everything in this file is executed **by you**, on the host. The agent writes
code and tests; it does not install packages, pull models, or start services.

Verified before hand-off (offline, no services):

- `pytest tests` → **167 passed in ~5 s, 0 warnings** (offline; a slow test means it reached a model)
- `python -c "import src.main"` → ok
- `python scripts/g1_smoke.py` → 1 chunk, 768-d non-zero embeddings,
  1 point, second run still 1 point (no duplication)
- Real PDF extraction: `Minerva.pdf` → 25 pages → 20 chunks, every chunk
  carries `page_number` / `page_end`

Not yet verified (needs your services): the live Postgres + Qdrant + Ollama
path. That is what the steps below check.

---

## 0. Do not reuse the checked-in `.venv`

`/data/.venv` was created on another machine (its `pip` shebang points at
`/home/susaki/...`) and its compiled wheels are glibc builds. Create a fresh
environment on the host:

```bash
cd backend-ai
python3.11 -m venv .venv          # use 3.11 or 3.12; 3.14 is untested upstream
source .venv/bin/activate         # Windows: .venv\Scripts\activate
python -m pip install --upgrade pip wheel setuptools
pip install -r requirements.txt
```

If `pip` itself fails, always call it as `python -m pip`.

If you already have a venv from before this file was updated, the two packages
most likely to be missing are:

```bash
pip install 'psycopg[binary]'      # SQLAlchemy 2.1 uses psycopg 3 for postgresql://
pip install pymupdf pdfplumber     # ETL document parsing
pip install 'deepagents>=0.7,<0.8' # 0.7 changed the backend API (see below)
```

On Python 3.14, `psycopg2-binary` may have no wheel; `psycopg[binary]` does,
and SQLAlchemy 2.1 selects it automatically.

---

## 1. Start infrastructure

From the repo root (`/data`):

```bash
docker compose up -d
docker compose ps                 # postgres, redis, qdrant should be Up
```

Check Qdrant:

```bash
python -c "import urllib.request; print(urllib.request.urlopen('http://localhost:6333/collections').read()[:200])"
```

---

## 2. Pull local models (you do this; the agent never does)

```bash
ollama pull nomic-embed-text      # 768-d embeddings, matches EMBEDDING_DIM
ollama pull qwen2.5:7b-instruct   # chat model; swap for what your RAM allows
```

Confirm:

```bash
python -c "import urllib.request,json; print(json.load(urllib.request.urlopen('http://localhost:11434/api/tags'))['models'])"
```

If you prefer a different chat model, set `OLLAMA_MODEL` in `.env`. The paid
providers (OpenAI / Anthropic / Gemini / Groq / DeepSeek) remain supported —
set `LLM_PROVIDER` and the matching key — but no paid call is made by any
script in this plan.

---

## 3. Configure

```bash
cp .env.example .env       # if .env does not exist yet
```

Minimum for the zero-cost path:

```dotenv
APP_ENV=development        # switch to "experiment" to make retrieval fail loudly
LLM_PROVIDER=ollama
OLLAMA_MODEL=qwen2.5:7b-instruct
OLLAMA_BASE_URL=http://localhost:11434
EMBEDDING_PROVIDER=ollama
EMBEDDING_MODEL=nomic-embed-text
EMBEDDING_DIM=768
QDRANT_URL=http://localhost:6333
DATABASE_URL=postgresql://postgres:postgres@localhost:5432/equity_research
```

`APP_ENV=experiment` is the important switch: `VectorService` raises
`RetrievalError` instead of returning `[]` or a zero vector, so a broken
embedder cannot be mistaken for "no matching documents".

---

## 4. Seed the database

```bash
python scripts/seed_db.py
```

---

## 5. Gate G0 — imports and unit tests

```bash
python -c "from src.app.factory import create_app; create_app(); print('app ok')"
python -m pytest tests -q
python -m pytest tests -q --durations=10
```

Expected: **167 passed in about 5 seconds, with 0 warnings**. Tests are offline by design (no
Postgres, Qdrant, or LLM). The duration check matters: the suite once took 575 s
because three compare tests built a `ChatOllama` client and waited on a live
model. Anything over ~30 s means a test reached the network or a model — read
the `slowest durations` list before trusting any latency number.

If collection fails, paste the first traceback — that is the next fix batch.

---

## 6. Gate G1 — one filing through the pipeline, offline

```bash
python scripts/g1_smoke.py
```

Expected:

```
chunks            : 1
embedding dim     : 768
loaded (run 1)    : 1
points (run 1)    : 1
loaded (run 2)    : 1
points (run 2)    : 1
G1 PASS
```

Then the live version against real services. Use the script — it resolves a
real company and filing row, so the vectors are actually retrievable by
`/chat/query`:

```bash
# text filing
python scripts/live_g1.py --ticker RELIANCE \
    --file uploads/filings/reliance_annual_report_e2e.txt

# page-number check on a multi-page PDF (skip the LLM enrichment for speed)
python scripts/live_g1.py --ticker TCS --file /path/to/a/filing.pdf \
    --filing-type annual_report --year 2024 --no-enrich
```

Expected on the text filing:

```
chunks   : 1
embedded : 1
pages    : [1]...[1] (1 distinct)
spans    : 0 chunk(s) cross a page boundary
points   : before=0 after=1 after_second=1
loaded   : 1 then 1
indexed  : ['company', 'company_id', 'filing_id', 'filing_type',
            'has_red_flag', 'page_number', 'section', 'year']
sample   : {'company': 'Reliance Industries', 'filing_type': 'annual_report',
            'section': 'management_discussion_and_analysis', 'page_number': 1,
            'page_end': 1, 'year': 2025, 'has_red_flag': True}
sources  : 1
  score 0.7xxx | page 1 | management_discussion_and_analysis | Reliance Industries Limited — Annual Report 2025 ...
G1 LIVE PASS
```

`sources` is the list `/chat/query` would return: the script calls
`VectorService.search_company_filings` with a question about the filing, which
is the same call the agent's `search_filings` tool makes. If it prints `0`, the
points are indexed but not retrievable, and G2 would cite nothing.

On a PDF you should see several distinct page numbers and some `spans`. The
script asserts `after_first == after_second` (no duplication on re-index) and
`after_first - before == len(chunks)`, and prints a sample payload.

**Re-index the demo filing before G2.** Chunking no longer restarts at every
heading, so the 72-word demo filing is now a single chunk with a new id. The
old points stay in Qdrant until they are replaced:

```bash
python scripts/live_g1.py --ticker RELIANCE \
    --file uploads/filings/reliance_annual_report_e2e.txt --replace
```

Expect `chunks: 1`, `points: before=0 after=1`, and `sources: 1` in G2. It was
3 before, because the filing was split at its two headings.

The manual equivalent, if you want to see the steps:

```python
from src.etl.document_processor import DocumentProcessor
from src.etl.text_processor import TextCleaner, SemanticChunker
from src.etl.embedding_generator import EmbeddingGenerator
from src.etl.load_task import ETLLoadTask

doc = DocumentProcessor().process_document(path)      # {"text", "pages", ...}
c = TextCleaner()
pages = [{"page_number": p["page_number"],
          "text": c.normalize_text(c.clean_text(p["text"])),
          "headings": p.get("headings") or []} for p in doc["pages"]]
chunks = SemanticChunker().chunk_pages(pages, company_id=str(company.id), ...)
chunks = EmbeddingGenerator().generate_document_embeddings(chunks)
print("loaded", ETLLoadTask().load_chunks(chunks))
```

Use `chunk_pages` on the page dicts, not `chunk_text` on the joined string —
`chunk_text` deliberately emits no `page_number`.

To remove one company's points again (for example after a test ingest):

```bash
python - <<'PY'
from src.etl.load_task import ETLLoadTask
from qdrant_client.models import Filter, FieldCondition, MatchValue
c = ETLLoadTask()._get_qdrant()
c.delete(
    "company_filings",
    points_selector=Filter(must=[FieldCondition(
        key="company", match=MatchValue(value="Tata Consultancy Services"))]),
)
print("remaining:", c.count("company_filings", exact=True).count)
PY
```

---

## 7. Gate G2 — one end-to-end answer

Start the API:

```bash
uvicorn src.main:app --port 8001
```

In another shell:

```bash
python scripts/g2_query.py \
    --query "What was Reliance Industries' revenue growth in the latest annual report?"
```

It resolves `testuser` to a UUID, posts to `/chat/query`, and prints the answer,
the structured `sources`, the latency, and whether the prose mentions a page.
Use `--user <uuid|email>` if you seeded a different user, and raise
`--timeout` if the local model is slow.

`sources` is only populated when the agent actually calls `search_filings`
during that turn. The four demo companies have structured financial rows, so
the agent can answer from those and cite nothing — an empty list there means
"no retrieval happened", not "the index is empty". G1 now prints the same list
directly, so check it there first; for a company with no structured rows (any
`reports_nse/` company) retrieval is the only answer path.

Record exactly what is wrong: no citation, `"Unknown"` company, empty
retrieval, or a correct answer. That list decides Stage 3 — do not add features
before it exists.

`sources` is now populated: each retrieval hit is recorded by the tool that
produced it and returned with `type` (`filing` or `upload`), `company`,
`filing_type`, `section`, `page_number`, `page_end`, `score`, and a text
snippet. The orchestrator cannot see sub-agent tool results, so the collection
happens in the tool, not in the final message list.

Expected shape for the Reliance question:

```json
{
  "type": "filing",
  "page_number": 1,
  "page_end": 1,
  "company": "Reliance Industries",
  "filing_type": "annual_report",
  "section": "management_discussion_and_analysis",
  "score": 0.739,
  "text": "Revenue has grown by 20% to ₹80,000 Cr driven by retail and Jio segments."
}
```

`sources: 0` now means one of two things, and `python scripts/g2_trace.py`
distinguishes them: no retrieval tool ran (the answer came from the structured
tables), or the tool returned `{"error": ...}` (which is not a citation).

The answer text also carries a page. The sub-agent is asked for `(page N)`
after each filing-derived statement; when it omits one, `ChatService` appends a
footer built from the same hits:

```
**Sources**
- page 1 — management discussion and analysis (filing dated 2025-03-31)
```

So `g2_query.py` should now end with `answer mentions a page: True`. The footer
is skipped when the prose already cites a page, and when nothing was retrieved.

### If G2 times out

A client timeout only closes the connection; the server keeps generating. Run
the staged diagnostic instead of guessing:

```bash
python scripts/g2_diagnose.py
```

It times, with a hard cap on each: config, Ollama reachability, embeddings,
retrieval (no LLM), one tiny chat completion, and the full agent. Read the
summary at the bottom.

- **Stage E is slow** (say >60 s for one word): the model is the problem, not
  the code. `deepseek-r1:8b` is a reasoning model — it emits long `think`
  blocks and is slow on CPU, and the deep agent makes several calls per turn.
  Switch to a tool-capable instruct model:

  ```bash
  # .env
  LLM_MODEL=qwen2.5:7b-instruct
  OLLAMA_MODEL=qwen2.5:7b-instruct
  ```

  ```bash
  ollama pull qwen2.5:7b-instruct
  ```

  `llama3.1:8b` also works. Keep `deepseek-r1:8b` for the "reasoning model"
  comparison row later — it is a legitimate configuration to report, just not
  the default for interactive gates.

- **Stage D fails**: retrieval, not the model. Check `company_id` and that the
  Reliance points are still in Qdrant.

- **Stage F alone is slow** while E is fast: the agent is looping. Lower
  `AGENT_RECURSION_LIMIT` (default 25) to fail fast and read the traceback.

`OLLAMA_TIMEOUT` (default 600 s) now caps a single Ollama request, so a stalled
generation raises instead of hanging the worker.

### Switching to a hosted chat model

Embeddings stay local (`EMBEDDING_PROVIDER=ollama`, `nomic-embed-text`, 768
dim), so **no re-index is needed** when only the chat model changes. The
existing Qdrant points remain valid.

`.env`:

```bash
LLM_PROVIDER=openai
LLM_MODEL=gpt-4o-mini
OPENAI_MODEL=gpt-4o-mini
OPENAI_API_KEY=sk-...
```

Then restart uvicorn (the agent and settings are cached) and confirm:

```bash
python scripts/g2_diagnose.py --skip-agent
```

Stage A prints the effective provider/model and whether the key is set; stage B
now only checks that the hosted key exists instead of probing Ollama.

Supported alternatives in the same block: `LLM_PROVIDER=deepseek` with
`DEEPSEEK_API_KEY`, or `LLM_PROVIDER=groq` with `GROQ_API_KEY`.

Cost note: the chat response already reports `tokens_used`, and
`scripts/g2_query.py` prints it, so each gate run is auditable. Keep the
provider/model with every recorded result — the paper's zero-cost claim applies
to the `ollama` configuration, not to a hosted one.

### If the answer ignores the indexed filing

Run the trace, which prints every tool call and tool result:

```bash
python scripts/g2_trace.py --no-agent   # retrieval only, no model cost
python scripts/g2_trace.py              # full agent trace, one run
```

`--no-agent` calls `search_company_filings` for RELIANCE directly. If it
returns hits but the full trace shows the question going to `doc-insight`, the
orchestrator misrouted — that was the G2 failure, fixed by scoping the document
sub-agent to requests that actually carry a document (`upload_id`, a URL, or a
file path). Restart uvicorn after changing agent code: the graph is cached per
process.

### Demo data must agree with the demo filing

`scripts/seed_db.py` skips a database that already has companies, so an
existing install keeps the original placeholder RELIANCE figures (revenue
₹12,000 Cr, 12% growth) while the indexed filing says 20% to ₹80,000 Cr. A
question about the filing then gets two different answers from two sources.

The seed rows were also dated `2025-12-31` (quarter 4) while the filing is
dated `2025-03-31`, so the agent could report a "fiscal year ending December
31, 2025" next to an excerpt from a different period. The demo period now
lives in one place, `src/demo_corpus.py`.

```bash
python scripts/align_reliance_demo.py --dry-run   # show the change
python scripts/align_reliance_demo.py             # apply
```

It updates the growth figure, re-dates the rows to FY2025, commits, and then
clears the Redis entries for that company. Without the cache clear the agent
keeps serving the pre-fix payload for up to six hours, which looks exactly like
the fix not working.

New seeds are already aligned; this is only for databases seeded before the
change.

### The demo filing was re-dated

`uploads/filings/reliance_annual_report_e2e.txt` now says "Annual Report 2025 —
for the year ended 31 March 2025", matching its metadata (it used to say 2023
while the metadata said 2025). Changing the file changes its sha256, so the
indexer creates a **new** filing row and new point ids; the old points would
otherwise stay retrievable alongside the new ones.

Re-index it once with `--replace`:

```bash
python scripts/live_g1.py --ticker RELIANCE \
    --file uploads/filings/reliance_annual_report_e2e.txt --no-enrich --replace
```

`--replace` deletes that company's existing points before loading. It is
company-wide, so on a database with several filings for one company, re-index
them all afterwards.

---

## 8. What to send back

1. `pytest -q` output (pass/fail line and first traceback if any).
2. `g1_smoke.py` output.
3. The live ETL output: chunk count, embedded count, point count before/after
   the second load.
4. The `/chat/query` response (redact keys).
5. Your hardware: CPU, RAM, GPU, and the exact `ollama list` output.
