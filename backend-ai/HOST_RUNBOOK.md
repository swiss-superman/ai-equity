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
# text filing (run test_e2e_full_flow.py once; it writes this file)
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
  `AGENT_RECURSION_LIMIT` (default 50; 25 is enough for the multi-agent route
  but too low for the single-agent baseline) to fail fast and read the
  traceback.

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

The demo filing text in `src/demo_corpus.py` now says "Annual Report 2025 —
for the year ended 31 March 2025", matching its metadata (it used to say 2023
while the metadata said 2025). `test_e2e_full_flow.py` writes that text to
`uploads/filings/` at run time; the file is not checked in. Changing the file changes its sha256, so the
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

---

## 9. Phase 2 — corpus, questions, and measurement runs

Phase 2 produces the paper tables. Every recorded run uses:

- chat: `gpt-4o-mini` (`LLM_PROVIDER=openai`)
- embeddings: `text-embedding-3-small`, 1536-d (`EMBEDDING_PROVIDER=openai`)

The zero-cost claim applies **only** to the local configuration
(`LLM_PROVIDER=ollama`, `EMBEDDING_PROVIDER=ollama`), which is kept in `.env`
as commented lines. Switching embeddings changes the vector size, so the
Qdrant collection must be recreated.

### 9.1 Build the corpus manifest

```bash
python scripts/build_corpus_manifest.py
```

Writes `research/corpus_manifest.json`: 14 filings, 7 companies, 5,581 pages,
with a sha256 per file. The indexer refuses a file whose hash changed.

### 9.2 Index one company first (pre-flight)

```bash
python scripts/index_corpus.py --dry-run
python scripts/index_corpus.py --recreate --only HINDUNILVR:FY2025
```

`--recreate` drops and recreates `company_filings` at the configured
dimension. The first run also creates the company/filing rows. Enrichment is
disabled, so indexing makes no chat-model call.

Expected on HUL FY2025: 236 pages, ~560 chunks, 231 pages with text, about
$0.008 of embedding spend. Then ask one question through the API:

> What did Hindustan Unilever report as revenue in FY2025? Cite the page.

The answer must come from the filing and carry a page number. If it refuses,
stop and send the response — do not index the other 13 yet.

### 9.3 Index the rest

```bash
python scripts/index_corpus.py
```

Resumable per filing. A filing already indexed with the same model and
dimension is skipped; `--force` re-embeds it. Embedding spend is appended to
`research/cost_ledger.jsonl`, so it counts against the same budget as the chat
runs. Expected total: ~$0.20 and roughly 20–30 minutes with OpenAI embeddings.

### 9.4 Generate the questions

```bash
python scripts/make_questions.py
```

No LLM, no Qdrant, no chunk cache. It opens the 14 PDFs and reads the
Statement of Profit and Loss with the PDF's word coordinates: rows are visual
lines, the two year columns come from the header, and the page's declared unit
(`₹ crores`, `` ` million ``, `Mn`) is converted to crore. Highlights pages and
notes are excluded, because they repeat the row names with other definitions.

Measured output on this corpus:

| Set | Count | What it is |
|---|---|---|
| `main` | 58 | revenue, net profit, basic EPS, and their growth (21 derived) |
| `period_pairs` | 10 | the same metric asked for FY2025 and FY2026; a grouping of 20 main questions, not extra turns |
| `controls` | 10 | the pair questions with the year omitted |
| `abstention` | 7 | FY2019 revenue, one per company, which the corpus cannot answer |

The ceiling is 70 (7 companies × 2 years × 5 metrics). Twelve are absent for
reasons, not by accident: Vodafone Idea reports a loss in both years (no profit,
EPS or profit growth), HUL's FY2026 EPS is printed twice — continuing and total
operations — and five growth questions are dropped because the later filing
restates the comparative. The script prints the real count; report it and do
not pad the set.

Output: `research/questions.json` with `main`, `period_pairs`, `controls`, and
`abstention`.

### 9.5 Run the suites

Start the API first on the port the scripts use (`8001`):

```bash
uvicorn src.main:app --port 8001
```

Then, in this order:

```bash
# Before spending: show which company row owns the indexed filings. A demo
# duplicate with no points is why UltraTech and Vodafone Idea answered from a
# quarterly table. No LLM call.
python scripts/diagnose_companies.py

# Already measured, do not rerun:
#   m3-04         retrieval, hit@10 34/58, value 28/37, page 31/58
#   calibration-03 10/10 after the plural-unit regrade
#   m2-01         router stability, one route
#   m4-01         fault checks, 5 of 6 detected

# The agent changed after calibration-03 (resolver, prompt, recursion cap).
# m1-02 is the confirmation; it includes the same Axis questions and the other
# six companies. N1 follows with the same question set.
python scripts/experiment.py m1 --run-id m1-02
python scripts/experiment.py n1 --run-id n1-02
```

`m1-02` and `n1-02` replace `m1-01` and `n1-01`: the company resolver now
picks the row that owns the filings, the prompt puts the filing before the
quarterly table and states the million-to-crore conversion, and the recursion
cap is 50 so the single-agent baseline can finish its tool loop. The projected
spend is about $0.63, taking the ledger from $0.86 to about $1.49 — just under
the $1.50 warning. Stop if the ledger crosses $1.50 and report the measured
number; do not start a second pass.
The measured set is 58 main (20 of them paired) + 10 controls + 7 abstention =
75 turns
before warm-ups. If the mean is above 25k tokens/turn, cut it with
`m1 --limit N` and report the measured number.

### 9.5.1 Final phase: two paid probes

These close the two measured gaps: route selection (not just stability) and the
abstention prompt confound. The API must be restarted only if it is not already
running; the prompt variant travels in the request body, so no restart is
needed between the two abstention runs.

```bash
# Route-selection probe: 18 labelled prompts, 3 per route, all six routes.
# ~$0.003.
python scripts/experiment.py m2 --run-id m2-02 --probe

# Abstention 2x2, the two missing cells. 7 turns each, ~$0.07 total.
# The recorded cells are pipeline+weak (m1-02, 2/7) and single+strict
# (n1-02, 7/7). These two complete the table.
python scripts/experiment.py m1 --run-id abst-pipe-strict \
    --only-suite abstention --prompt-variant strict --warmup 0
python scripts/experiment.py n1 --run-id abst-single-weak \
    --only-suite abstention --prompt-variant weak --warmup 0
```

`--only-suite abstention` runs only the 7 absent-year questions and skips the
main and control turns; `--warmup 0` is required because the warm-up turns are
main questions and would otherwise spend on the wrong suite.

The prompt variant is carried in the `/chat/query` body
(`prompt_variant: current | strict | weak`). `current` reproduces the recorded
runs: pipeline weak, single strict. `strict` appends the same
"do not answer from memory" sentence the single agent already has; `weak`
removes it from the single agent.

Before starting, confirm the ledger and the approval: the recorded total was
**$1.667827**, the three commands are budgeted at about **$0.072**, and the
projected end state was about **$1.740**. These were the only paid runs approved
for this phase; the 53 main questions were not rerun.

**Recorded outcome** (commit `5ebc5af`, ledger now **$1.734801**):

| Run | Result | Spend |
|---|---|---:|
| `m2-02` | 10/15 in-scope prompts reached the intended route; comparison 0/3, thematic 1/3, doc-insight excluded (`upload_id=none`) | $0.003653 |
| `abst-pipe-strict` | 4/7 strict, 2 hedged, 1 answered | $0.035032 |
| `abst-single-weak` | 3/4 usable strict, 1 hedged, 3 HTTP 500 at 44–49 s | $0.028288 |
| `abst-single-weak-retry` | a0002 completed and regraded to strict; a0004/a0006 failed again at 44–46 s | $0.016605 |

`m2-02`'s manifest hash is the pre-correction probe file: the thematic label was
`thematic`, and the registered sub-agent is `thematic-discovery`. The run record
is unchanged; the paper reports the raw 9/18 and the corrected 10/15.

To finish the three failed `abst-single-weak` turns (~$0.018), re-run only those
ids. The analysis and the export merge the retry into the same cell:

```bash
python scripts/experiment.py n1 --run-id abst-single-weak-retry \
    --only-suite abstention --only-ids a0002,a0004,a0006 \
    --prompt-variant weak --warmup 0
```

The retry ran at `7e9847b`: one turn completed, two failed again. The cell is
now 4 strict / 1 hedged / 2 failed, n=7, and the ledger is **$1.751407**. The
two failures were the agent reaching the recursion limit, not a transport
error; the 44–46 s timing and the 15-call loop on the successful turn are
consistent with that.

Then rebuild the tables with the baseline row and the new runs:

```bash
python scripts/analyse.py \
  --runs m3-03 m3-04 calibration-03-regraded m1-02 n1-02 m2-01 m4-01 m2-02 \
  --out ../outputs/tables-final
python scripts/export_evidence.py
```

### 9.6 Budget

The ledger is the authority, not the process:

```bash
python - <<'PY'
from src.services import cost_ledger
print(cost_ledger.total())
PY
```

| Control | Value |
|---|---|
| Warn | $1.50 |
| Hard stop | $2.50 |

Every suite checks the ledger before each call and refuses to cross the stop.
The embedding spend from indexing is already in the total.

### 9.7 Tables

```bash
python scripts/analyse.py
```

Writes markdown and CSV to `outputs/tables/`:

- `runs_summary` — per-run accuracy, latency, tokens, cost
- `<m1-run>_by_suite`, `_by_company`, `_by_metric`
- `m3_retrieval` — hit@1, hit@5, hit@10, value in top-k, gold page in top-k, MRR@10
- `<m2-run>_routing`, `_confusion` — stability, same question five ways
- `<m2-run>_probe`, `_probe_by_route` — route selection, from `m2 --probe`
- `abstention_2x2` — strict / hedged / answered / failed by architecture and prompt
- `m4_faults`
- `n1_ablation` — paired multi vs single, McNemar p
- `ledger` — spend by kind and model

### 9.8 What to send back for Phase 2

1. `outputs/runs/*/manifest.json` and `summary.json` for every run.
2. `outputs/tables/*.md`.
3. The `ledger` table and `cost_ledger.total()`.
4. Any run whose `stopped` field is non-null.
5. The HUL pre-flight question and answer.
