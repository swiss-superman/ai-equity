# Refactoring record

From the codebase that was handed over with the submitted paper to the system
whose behaviour the rewritten paper reports. This file is the detailed account
of what the senior's version contained, what it claimed but did not contain,
what was removed, what was repaired, what was added, and which evidence backs
each statement.

Everything here is checkable against git and the files named. No number in this
document is an estimate unless it is labelled as one.

---

## 0. The two endpoints

| Endpoint | Commit | Date | What it is |
|---|---|---|---|
| Handover | `c9ba4e1` | 2026-07-13 | Last commit before the refinement started. This is "the senior's version". |
| Measured | `HEAD` | 2026-11-29 | The code that produced every number in `paper/manuscript.md`. It is unchanged since `5ebc5af` apart from two abstention phrases added to the grader, which the offline regrade uses. |

The refinement is the range `c9ba4e1..HEAD`. It touches `backend-ai/` and adds
`research/`, `paper/` and `reports_nse/`. The React frontend is untouched
(`git diff --stat c9ba4e1..HEAD -- frontend` is empty).

Size of the change in the backend:

| Area | Lines added | Lines removed |
|---|---:|---:|
| `backend-ai/src` | 2,524 | 410 |
| `backend-ai/scripts` | 5,513 | 13 |
| `backend-ai/tests` | 3,876 | 1 |
| **Total (105 files)** | **11,913** | **424** |

The scripts line count is dominated by the measurement harness, which did not
exist at handover (Section 6).

To see the whole change:

```bash
git diff --stat c9ba4e1..HEAD
git diff c9ba4e1..HEAD -- backend-ai/src/agents
```

---

## 1. What the senior's version was

### 1.1 Stack and layout

A working FastAPI backend plus a React frontend for an Indian equity research
product:

- FastAPI, SQLAlchemy 2, PostgreSQL, Redis/Celery, Qdrant.
- LangGraph + `deepagents` for the agent layer.
- Ollama by default (`deepseek-r1:8b` chat, `nomic-embed-text` embeddings at
  768 dimensions); OpenAI, DeepSeek and Groq also configurable.
- ETL: PyMuPDF/pdfplumber extraction, 512-word chunks with 50-word overlap,
  an LLM enricher (timeline summary + red flags), Qdrant upsert.
- Six registered sub-agents: `company-analysis`, `comparison`, `portfolio`,
  `news-sentiment`, `doc-insight`, `thematic-discovery`.
- A `users` domain that stores an expertise preference.

### 1.2 What the code could actually do

Verified by reading `c9ba4e1` and by the first live runs:

- It imported and served HTTP.
- It could index a text filing and retrieve from it, but page numbers were not
  stored, so no answer could cite a page.
- `get_latest_financials` raised `NameError` on every call: the function used
  `service` without ever assigning it (`src/agents/tools/financial.py:29`).
- `VectorService` returned `[]` on every failure, including a Qdrant
  `ValidationError`, so "no results" and "broken query" were indistinguishable.
- `MatchValue(any=filing_types)` is not a valid qdrant-client call
  (`src/services/vector_service.py:59`); it needed `MatchAny`.
- Re-indexing duplicated points because ids were random UUIDs.
- The chunker restarted at every regex section match. "Financial Statements"
  occurs 219 times in the HUL annual report, so one filing became 876 chunks
  averaging 318 words, 64% of them mislabelled.
- Filing questions were routed to `doc-insight`, which has nothing to read
  without an upload, so it replied "please upload the document".
- `/chat/query` returned `data_sources` containing one entry: a link to the
  chat session itself. No retrieved page, no score, no filing name.
- The demo corpus (Reliance, TCS, HDFC Bank, Infosys) had synthetic financial
  rows, seeded with a period that did not match the indexed filing, so one
  answer could mix two periods.
- 54 tests, two of them stale. Three compare tests called a live model, so the
  suite took 575 s.

### 1.3 What the paper claimed

From `research/OriginalPaper.pdf` (38 pages; `research/Minerva.pdf` is a
25-page condensed copy missing Tables 2 and 3):

| Claim | Where | Value |
|---|---|---|
| Sub-agents | §1.3 C1, §5.1, Table 1 | seven, including a **Causal Detective** |
| Routing precision | Abstract, Table 5 | 94.3% macro, 350 labelled queries |
| Retrieval | Abstract, Table 4 | MRR 0.87 hybrid; 0.89 with metadata filtering |
| Embeddings | §4.3 | 768-dimensional `nomic-embed-text` |
| Retrieval benchmark | §8.1.1 | 200 QA pairs over 50 filings, expert-annotated |
| Intent benchmark | §8.1.1 | 350 queries labelled by financial analysts |
| Causal benchmark | §8.1.1, Table 6 | 40 historical geopolitical events |
| Causal knowledge base | §6.2 | 11 chains, 19 sector matrices, `seed_causal_data.py` |
| Real-time signals | Abstract, §6.4 | GDELT event feeds and commodity prices |
| Expertise adaptation | Abstract, §4.3 | re-rank context by novice vs analyst |
| Expert evaluation | Table 8 | 5-point Likert, n = 60 responses |
| Latency | Table 7 | p50 11.8 s for cross-agent, 2.1 s single-agent |

---

## 2. The gap: claims the code could not support

This is the central finding of the audit, and the reason the paper was
rewritten rather than resubmitted.

| Paper claim | In the handed-over code | Verdict |
|---|---|---|
| Seven sub-agents, one of them causal | Six sub-agents; no causal module, prompt, tool or route | Not implemented |
| 11 causal chains, 19 sector matrices | No `seed_causal_data.py`; no occurrence of "causal" in `src/` | Not implemented |
| GDELT feed, commodity signals | No GDELT client, no commodity feed, no scheduler | Not implemented |
| Expertise-adaptive re-ranking | A `users` preference column; retrieval never reads it | Not implemented |
| 200 expert-annotated QA pairs | No benchmark file, no annotation record | Not reproducible |
| 350 analyst-labelled intent queries | No label file | Not reproducible |
| 94.3% routing precision | No routing evaluation code or record | Not reproducible |
| MRR 0.87 / 0.89 | No retrieval evaluation code or record | Not reproducible |
| Expert Likert n = 60 | No questionnaire, responses or analysis | Not reproducible |
| 768-d embeddings | True as a default, but no evaluation attached to it | Config only |
| Page-level citations | Page numbers were not even stored | Not implemented |
| $0 / local-model claim | True for `ollama`; every recorded number here is paid OpenAI | Scope error in the old framing |

Two things follow. First, the submitted numbers could not be traced to any
artifact in the repository. Second, several of the described components did not
exist at all, so there was nothing to re-run: they had to be cut or built.

The decision recorded in `research/ResearchPlan.md` and
`research/Phase_2_Plan.md` was to keep only what could be measured on the
machine that was available, with a programmatic gold standard and no human
annotators.

---

## 3. What was removed, and why

Nothing was deleted from the product to make the numbers look better. The cuts
are scope cuts: a component either had no code, or could not be measured without
domain experts or paid data.

| Removed from the paper | Code status | Why |
|---|---|---|
| **Causal engine** (11 chains, 19 matrices, Table 6) | Never existed | No implementation to evaluate; building and validating it is a separate paper |
| **Seventh agent (Causal Detective)** | Never existed | Only six sub-agents are registered |
| **GDELT / commodity real-time feed** | Never existed | External dependency, no key, no stored events |
| **Expert Likert evaluation (Table 8)** | Never existed | Requires domain experts, which the project explicitly excludes |
| **200-pair expert benchmark** | Never existed | Gold must be programmatic; replaced with statement-read gold |
| **350-query intent benchmark** | Never existed | Replaced with 150 stability calls + 18 route-selection prompts |
| **94.3% routing / 0.87 MRR headline** | No artifact | Replaced with measured 10/15 route selection and MRR@10 0.3219 |
| **Expertise-adaptive re-ranking** | Preference stored, never used | Not measurable without a user study; the profile stays in the product, out of the paper |
| **Thematic co-movement evaluation** | Agent exists, no evaluation | No labelled theme data; the agent is kept but not scored |
| **LLM pre-summarisation in the index path** | Code exists, disabled for indexing | It would put model-written text into the retrieval corpus and confound the measurement; `index_corpus.py` replaces `enrich_filing` with an empty enrichment (`scripts/index_corpus.py:242`) |
| **768-d `nomic-embed-text`** | Was the default | Replaced for the recorded runs by `text-embedding-3-small` at 1,536-d, because the measurement host had no local embedding model and the paid budget was approved; the default in code is unchanged |

What was deliberately **kept**:

- All six sub-agents, including `thematic-discovery` (unmeasured, but present).
- The enricher code (used by the product path, not by the benchmark index).
- The demo corpus (separate from the benchmark companies).
- Ollama as the default provider; the paid configuration is opt-in.

Three sets of documents were also deleted: the root `plan.md`, `plans/` and
`docs/`. They described a stack and a completion level the code never had
(Pinecone, LlamaIndex, Selenium, "Iris", about 80% complete), and nothing in
the repository referenced them. They are superseded by `REPO_GUIDE.md`,
`HOST_RUNBOOK.md` and this record. The plans the runs used are
`research/ResearchPlan.md` and `research/Phase_2_Plan.md`, which are kept.

---

## 4. What was broken, and what was fixed

Each item states the symptom, the cause, the fix, and the evidence. The commit
is the primary evidence; the test count is the offline check at that commit.

### 4.1 Runtime and import failures

| # | Symptom | Cause | Fix | Commit |
|---|---|---|---|---|
| B1 | Every `get_latest_financials` call returned an error string | `service` used but never assigned | `service = FinancialService(db)` | `dfed920` |
| B4 | Duplicate method definition shadowed one implementation | Two `generate_document_embeddings` defs | Removed the dead one | `dfed920` |
| B6 | CI imported a module that does not exist | Stale import | Fixed the import | `dfed920` |

Evidence: `backend-ai/CHANGES.md` §B1–B6; the suite went from 54 tests (two
stale) to 148 passing offline tests at `dfed920`.

### 4.2 Retrieval and indexing

| Symptom | Cause | Fix |
|---|---|---|
| A broken query looked like "no results" | `VectorService` caught everything and returned `[]` | `RetrievalError`, `_fail_loudly` under `APP_ENV=experiment`, stack traces, `health_check()` |
| Filing-type filter raised `ValidationError` and was swallowed | `MatchValue(any=...)` | `MatchAny(any=...)`, filing types normalised to `annual_report` |
| Re-indexing duplicated the corpus | Random point ids | Deterministic ids from content hash; re-index overwrites |
| Filters scanned the collection | No payload indexes | Eight payload indexes |
| `process_filing` returned a bare list on one path | Two return shapes | Always `{"chunks", "enrichment"}` |
| No page could be cited | Page numbers discarded at extraction | Per-page PDF/PPTX extraction; `page_number` and `page_end` on every chunk |
| One filing became 876 mislabelled chunks | Regex section matches restarted the chunk stride | Fixed 512/50 stride; section labels from font size, carried forward; HUL: 876 → 560 chunks, 318 → 511.8 words, 2.4 s → 0.4 s |

Evidence: `dfed920`, `16eb9f5`, `backend-ai/CHANGES.md` "Stage 3" and the
chunking section. Chunking was **not** changed after `16eb9f5`: the measured
runs use 512 words / 50 overlap.

### 4.3 Routing

Three separate defects, found in this order:

1. **Filing questions went to `doc-insight`.** It has nothing to read without
   an upload, so it asked the user to upload an already-indexed report.
   Fix: `doc-insight` is mounted only when an `upload_id`, an http(s) URL or a
   document path is present; the orchestrator prompt gained an "Indexed filings
   vs uploads" section and the `upload_id=none` rule; the company sub-agent
   description now claims annual reports.
2. **The company resolver missed legal suffixes.** The model says "UltraTech
   Cement Ltd"; the indexed row is "UltraTech Cement". The lookup failed, the
   FMP fallback registered a second company with no filings, and the agent
   answered annual questions from a quarterly table. Fix: suffix stripping,
   exact ticker first, prefer the row that owns filings, reuse an existing
   ticker; `scripts/diagnose_companies.py` prints rows, filing counts and
   Qdrant points before a paid run.
3. **The orchestrator's routing table omits `thematic-discovery`.** The schema
   offers it, the table does not list it. This is still true and is reported as
   a measured cause of two thematic misses in `m2-02`, not silently fixed,
   because changing it changes routing behaviour.

Evidence: `dfed920` (1), `f3b2cbf` (2), `5ebc5af` + `paper/tables/m2-02_probe.md`
(3). The resolver fix moved UltraTech from 0/9 to 3/10 and Vodafone Idea from
0/4 to 2/4 in `m1-02`.

### 4.4 Citations

| Symptom | Cause | Fix |
|---|---|---|
| No retrieved page in the API response | The orchestrator never sees sub-agent tool results | Request-scoped `citation_collector.py` ContextVar; `/chat/query` returns `sources` with company, filing type, section, page, score |
| An answer with no page looked sourced | Nothing appended a footer | `citations.py` appends a page footer when the answer cites no page |
| A chunk spanning 492–493 was graded a miss when cited as "page 492" | Sources rendered one page | Sources render "pages N-M"; `page_citations` expands ranges; the prompt asks for the same form |

Evidence: `dfed920`, `2adbc71`; the Axis Bank net-profit regrade is the test
case (page 493).

### 4.5 Grading

The first calibration produced ten answers. Re-grading them offline, without
model calls, exposed four defects:

1. Page ranges (above).
2. EPS was quoted as "₹85.28", "85.28 per share" and bare "85.28"; only some
   forms matched. All three now match with a 0.01 band.
3. "Net profit decreased by 6%" was read as +6. Decline/increase words are now
   read.
4. The API returns `gpt-4o-mini-2024-07-18`; the price table only had
   `gpt-4o-mini`, so the ledger raised instead of pricing the call. Dated
   aliases are now resolved.

Also fixed: reusing a `--run-id` appended to the old `turns.jsonl`, so a
summary could claim ten turns while the file held thirteen. A non-empty
`turns.jsonl` now stops the run.

Evidence: `2adbc71`; `calibration-03` was 7/10 as stored and **10/10** after an
offline regrade (`calibration-03-regraded`). The regrade is recorded, not
overwritten.

### 4.6 Harness correctness

These are bugs in the measurement, not in the product. They matter because
each one would have inflated or deflated a published number.

| Bug | Effect if unfixed | Fix |
|---|---|---|
| Period-pair copies were separate turns | 20 duplicate answers, double charge | Deduplicate on prompt + company + year; `pair_id` joins the two years |
| Abstention questions inherited the run suite | Wrong per-suite denominators | `suite="abstention"` on the question |
| Default API port 8000 | Calibration failed with connection refused | Default 8001, matching the runbook |
| "Value in top-k" divided by all 58 questions | Understated numeric coverage | Divide by the 37 numeric questions; print `n/a` where unmeasured |
| `m3-03` ran at k=50 but the table hid k | Compared different depths | The table carries `k` |
| A reused run id appended turns | Summary disagreed with the file | Refuse a non-empty `turns.jsonl` |
| Probe runs keyed on `question_id` | `m2-02` crashed the analysis | Probe-shaped tables keyed on `probe_id` |
| Route probe labelled the thematic route `thematic` | `r17` scored a miss although it reached `thematic-discovery` | Label corrected in `routing_probe.json`; the run record is unchanged and the paper reports raw 9/18 and corrected 10/15 |

Evidence: `40d8aa0`, `3910245`, `9962057`, `2adbc71`, `5ebc5af`.

### 4.7 Agent reliability

| Symptom | Cause | Fix |
|---|---|---|
| Single agent hit a recursion cap on 6 of 48 questions and the run stopped after three HTTP 500s | LangGraph default cap 25 | Cap 50: enough for one tool loop, still bounded |
| q0053 (UltraTech FY2025 profit growth) takes ~41 s and returned HTTP 500 | Long tool loop on a derived question | Not fixed; excluded from the paired n=52 and reported as a reliability defect |
| Arithmetic in prose was sometimes wrong | The model wrote formulas and then mis-evaluated them | `calculate` tool; the company prompt requires it for growth and percentages |

Evidence: `f3b2cbf` (cap), `6dc98a4` (calculator), `92b7ab7` (q0053).

### 4.8 Retrieval ranking

At depth 50, the gold statement page was inside the dense top 50 for 36 of 58
questions and the printed value for 30 of 37, against 15 and 22 inside the top
10. That is a ranking problem, not recall.

Fix: `search_company_filings` fetches `min(100, max(50, limit * 5))` dense
candidates, then BM25 reranks them, with the dense score kept as a 0.2 z-score
tie-breaker so a paraphrase with no lexical overlap keeps semantic order. No
reindex, no second embedding call.

Measured: hit@1 8.6% → 15.5%, hit@5 13.8% → 55.2%, hit@10 31.0% → 58.6%,
MRR@10 0.1374 → 0.3219 (`m3-03` vs `m3-04`, same 58 questions, same 50
candidates).

---

## 5. What was added

All of this is new; none of it existed at `c9ba4e1`.

| File | Purpose |
|---|---|
| `research/questions.json` | 58 main (21 derived), 10 period pairs, 10 controls, 7 abstention, with gold value, unit, pages and pair ids |
| `scripts/make_questions.py` | Reads gold from the Statement of Profit and Loss by PDF word coordinates; unit conversion to crore; basic EPS over diluted; drops ambiguous rows and restated comparatives |
| `scripts/build_corpus_manifest.py` | 14 filings, 7 companies, 5,581 pages, sha256 per file |
| `scripts/index_corpus.py` | Manifest-driven, resumable indexing; 1,536-d embeddings; hard failure on a missing vector; enrichment disabled for the benchmark |
| `scripts/experiment.py` | M1/N1 over HTTP, M2 stability and route probe, M3 retrieval, M4 fault injection; ledger budget check; stop after three errors; `--only-suite`, `--only-ids`, `--prompt-variant` |
| `scripts/single_agent.py` | The N1 baseline: same model, tools and company prompt, one ReAct loop |
| `src/services/usage_collector.py` | Per-turn input/output tokens and tool calls |
| `src/services/cost_ledger.py` | Append-only JSONL ledger with per-call pricing |
| `src/services/answer_grading.py` | Numeric matching with tolerance, page matching, abstention detection |
| `scripts/analyse.py` | Every table in the paper, including the paired McNemar test and the abstention 2×2 |
| `scripts/regrade_run.py` | Re-grade a stored run with no model calls |
| `scripts/export_evidence.py` | CSV projection of the run records for audit |
| `src/services/lexical_rerank.py` | BM25 rerank over dense candidates |
| `src/agents/tools/calculator.py` | Safe arithmetic evaluation for growth rates |
| `scripts/diagnose_companies.py` | Pre-run check of resolver rows, filing counts and Qdrant points |
| `research/routing_probe.json` | 18 labelled route-selection prompts, 3 per route |
| `paper/evidence/README.md` | The provenance chain: corpus, gold, index, runs, grading, export |
| `paper/manuscript.md` | The rewrite |

The harness was added in `f498b3f`. Before that commit the repository had no
way to ask a question, record the answer, grade it or cost it.

---

## 6. Measured evidence, claim by claim

Every row names the run and the artifact that contains the raw record. Run
records live in `outputs/runs/<run>/turns.jsonl` (gitignored); the CSVs in
`paper/evidence/` and the tables in `paper/tables/` are the versioned audit
trail.

| Claim in the paper | Value | Run | Artifact |
|---|---|---|---|
| Corpus | 14 filings, 7 companies, 5,581 pages | — | `research/corpus_manifest.json` |
| Benchmark size | 58 main (21 derived), 10 pairs, 10 controls, 7 abstention | — | `research/questions.json` |
| Multi-agent main accuracy | 27/53 = 50.9% | `m1-02` | `paper/evidence/m1-02_main.csv` |
| Multi-agent numeric / page | 71.7% / 54.7% | `m1-02` | same |
| Single-agent main accuracy | 10/52 = 19.2% | `n1-02` | `paper/evidence/n1-02_main.csv` |
| Paired gap | 51.9% vs 19.2%, +32.7 pp, McNemar p = 0.0001 | `m1-02` + `n1-02` | `paper/evidence/ablation_pairs.csv` |
| Numeric parity | 73.1% vs 73.1% | paired | same |
| Page gap | 55.8% vs 23.1% | paired | same |
| Dense retrieval | hit@1 8.6%, hit@5 13.8%, hit@10 31.0%, MRR@10 0.1374 | `m3-03` | `paper/tables/m3_retrieval.md` |
| Reranked retrieval | hit@1 15.5%, hit@5 55.2%, hit@10 58.6%, MRR@10 0.3219 | `m3-04` | same |
| Router stability | 150/150 top-1 agreement, all `company-analysis` | `m2-01` | `paper/tables/m2-01_routing.md` |
| Route selection | 10/15 in-scope; company/portfolio/news 3/3, comparison 0/3, thematic 1/3; doc-insight excluded | `m2-02` | `paper/tables/m2-02_probe.md` |
| Fault detection | 5 detected, 1 correct empty result | `m4-01` | `paper/tables/m4_faults.md` |
| Controls | 2/10 coherent, 10/10 state a year | `m1-02` | `paper/tables/m1-02_controls.md` |
| Abstention 2×2 | pipeline 2/7 → 4/7; single 7/7 and 4/5 (2 HTTP 500) | `m1-02`, `abst-pipe-strict`, `n1-02`, `abst-single-weak(-retry)` | `paper/evidence/abstention_2x2.csv` |
| Cost | 492 ledger entries, $1.751407 | all | `research/cost_ledger.jsonl`, `paper/tables/ledger.md` |
| Gold audit | 72/76 gold pages contain the value; 4 exceptions are negative derived growth rates | — | `paper/evidence/README.md` §5 |
| Citation audit | all 10 citation-only misses genuine; q0013 one page off; q0046 million→crore | — | `paper/evidence/README.md` §5 |
| Tests | 329 passing offline | — | `pytest` |

### 6.1 The 26 misses

Hand-coded in `research/failure_taxonomy_m1-02.md` and reviewed twice
(`f97c51e` corrected two codings):

| Category | Count |
|---|---:|
| Citation only (right number, wrong page) | 10 |
| Consolidated vs standalone | 4 |
| Wrong line item or calculation | 6 |
| Unit or scale | 2 |
| Retrieval or abstention | 4 |

The dominant failure is provenance, not arithmetic. That is also the headline
result: the two architectures extract numbers equally well and differ almost
entirely in whether they cite the statement page.

### 6.2 Run inventory

| Run | Suite | n | Result | Spend | Commit |
|---|---|---|---:|---:|---|
| `calibration-03` / `-regraded` | m1 | 10 | 7/10 stored, 10/10 regraded | $0.062498 | `9962057` |
| `m1-01` | m1 | 75 | superseded | $0.343560 | `9962057` |
| `n1-01` | n1 | 42 | incomplete, superseded | $0.175227 | `9962057` |
| `m1-02` | m1 | 75 | 27/53 | $0.424710 | `29d89ea` |
| `n1-02` | n1 | 75 | 10/52 | $0.382449 | `29d89ea` |
| `m3-03` | m3 | 58 | hit@10 31.0% | — | `2adbc71` |
| `m3-04` | m3 | 58 | hit@10 58.6% | — | `9962057` |
| `m2-01` | m2 | 150 | 100% agreement | $0.026123 | `9962057` |
| `m2-02` | m2 | 18 | 10/15 in scope | $0.003653 | `5ebc5af` |
| `m4-01` | m4 | 6 | 5 detected | — | `40d8aa0` |
| `abst-pipe-strict` | m1 | 7 | 4/7 strict | $0.035032 | `5ebc5af` |
| `abst-single-weak` | n1 | 7 | 3/4, 3 failed | $0.028288 | `5ebc5af` |
| `abst-single-weak-retry` | n1 | 3 | 1 completed, 2 failed again | $0.016605 | `7e9847b` |

`m1-01`/`n1-01` are kept for audit and are never quoted: the resolver,
recursion cap, prompt and grading all changed before `m1-02`/`n1-02`.

---

## 7. Contract changes and default behaviour

The rule was: changes are additive; a contract change is allowed only as a
documented bug fix; the default behaviour stays what the recorded runs used.

| Change | Contract impact | Default behaviour |
|---|---|---|
| `/chat/query` returns `sources` | Additive response field | Same answer text |
| `search_company_filings` takes `chunk_id`, `ticker`, `year` | Additive filter | Same call without filters |
| `search_company_filings` reranks 50 candidates | Retrieval ordering changes | This is the measured configuration; the dense path is still the first stage |
| `process_filing` always returns a dict | Bug fix (one path returned a list) | Callers that used the dict path are unchanged |
| `doc-insight` mounted only with a document | Bug fix (it could not answer without one) | All other sub-agents unchanged |
| `MatchAny` instead of `MatchValue(any=)` | Bug fix (the old call raised) | Same filter semantics |
| Deterministic point ids | Bug fix (re-index duplicated) | Same collection shape |
| Recursion cap 25 → 50 | Bug fix (6/48 questions hit it) | Still bounded |
| `calculate` tool | Additive | The prompt requires it only for growth and percentages |
| `--only-suite`, `--only-ids`, `--prompt-variant` | Harness only | No product path reads them |
| Provider defaults | Unchanged | `ollama` remains the default; OpenAI is opt-in |

No dependency was installed by the agent. `requirements.txt` changes were
declared and the owner installed them: `deepagents>=0.7,<0.8` (the 0.7 memory
API), `psycopg[binary]` (SQLAlchemy 2.1 maps `postgresql://` to psycopg 3),
`rank_bm25`, `tiktoken`. `pytest.ini` and `conftest.py` were added so the suite
runs offline in about 5 s.

---

## 8. What the refinement did not do

- It did not build the causal engine, the GDELT feed or a seventh agent.
- It did not reproduce the expert Likert study, and it does not claim to.
- It did not measure the thematic, comparison, portfolio or news routes for
  answer accuracy. Route selection is measured on three prompts each; answer
  quality on those routes is not.
- It did not tune chunk size or overlap. 512/50 is the same as handover.
- It did not use a local model for the recorded numbers. Every number is
  `gpt-4o-mini` + `text-embedding-3-small`, and the ledger is the receipt.
- It did not make the $0 claim. That claim belongs to the `ollama`
  configuration only.
- It did not touch the frontend.

---

## 9. Reproduce

```bash
# corpus and gold
python scripts/build_corpus_manifest.py
python scripts/make_questions.py

# index (paid: embeddings)
python scripts/index_corpus.py

# a run (paid: chat); the API must be on 8001
uvicorn src.main:app --port 8001
python scripts/experiment.py m1 --run-id m1-02
python scripts/experiment.py n1 --run-id n1-02

# free: retrieval and faults
python scripts/experiment.py m3 --run-id m3-03 --k 50
python scripts/experiment.py m3 --run-id m3-04 --k 10
python scripts/experiment.py m4 --run-id m4-01

# free: tables and evidence
python scripts/analyse.py --runs <run ids> --out ../outputs/tables-final
python scripts/export_evidence.py --out ../paper/evidence
pytest
```

The evidence README (`paper/evidence/README.md`) is the authoritative
provenance document; this file is the narrative of the code changes.

---

## 10. Open items at the time of writing

1. **`abst-single-weak` has two failed turns** (a0004, a0006; HTTP 500 at
   44–46 s on both the first attempt and a retry). The retry of a0002 completed
   and is counted after an offline regrade, so the cell reads 4/5 with two
   failures. The cause is the recursion limit (50 graph steps), confirmed from
   the server error.

2. **The orchestrator prompt does not list `thematic-discovery`.** The schema
   offers it, the routing table omits it. Fixing it changes routing behaviour,
   so it should be its own measured change, not a silent edit.

3. **The venue template.** The manuscript is Markdown because no pandoc or
   LaTeX toolchain is installed. Conversion waits for the template.
