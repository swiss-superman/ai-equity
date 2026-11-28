# Phase 2 — measurement plan (real numbers only)

Status: the system runs and the claims that were testable have been tested. This
plan covers what is measured next, on the NSE corpus now in `reports_nse/`.
Nothing in it requires domain experts, paid annotators, or a new model.

Everything here is a measurement. If a number cannot be produced honestly, the
table says so instead of estimating it.

---

## 1. What this produces

| Suite | Produces | Paper section |
|---|---|---|
| M1 | latency p50/p95, tokens in/out, cost per query, by query tier | system evaluation |
| M2 | top-1 route stability under paraphrase, typo, ticker, Hinglish | routing |
| M3 | retrieval hit rate on questions with a known answer chunk | RAG |
| Phase 2 | answer accuracy: numeric match, page match, abstention | RAG / grounding |
| N1 | multi-agent vs single-agent on the same 120 questions | the central claim |
| M4 | failure taxonomy from fault injection | robustness |
| N2 (optional) | theme co-movement against price series | thematic discovery |

M1 and Phase 2 share the same 120 runs: one run yields latency and accuracy.
That is deliberate — it keeps cost down and guarantees the latency number and
the accuracy number come from identical conditions.

---

## 2. Current state

Verified, with evidence in `outputs/`:

- routing to the company agent for filing questions, and abstention when no
  filing is indexed;
- retrieval from an indexed filing, with `sources` carrying `page_number`,
  `page_end`, `section`, `filing_date`;
- answers that state the correct period and value, and cite a page;
- 163 offline tests in ~5 s.

Not claimed:

- comparison, thematic, portfolio and news routes have not been exercised live;
- retrieval quality has never been measured at corpus scale;
- no result in this plan exists yet.

The demo corpus (Reliance, TCS, HDFC Bank, Infosys) contains synthetic
financial rows. Benchmark companies are disjoint from it and have **no**
structured rows, so the only path to an answer is the filing. This is a design
requirement, not a convenience: it prevents the synthetic data from leaking
into an accuracy number.

---

## 3. Corpus

14 NSE annual reports, 7 companies × 2 fiscal years.

| Company | Ticker | Sector | FY2025 pages | FY2026 pages |
|---|---|---|---|---|
| ONGC | ONGC | Energy | 709 | 697 |
| Hindustan Unilever | HINDUNILVR | FMCG | 236 | 246 |
| Maruti Suzuki | MARUTI | Auto | 254 | 270 |
| Sun Pharmaceutical | SUNPHARMA | Pharma | 327 | 345 |
| UltraTech Cement | ULTRACEMCO | Materials | 293 | 327 |
| Vodafone Idea | IDEA | Telecom | 361 | 372 |
| Axis Bank | AXISBANK | Financials | 554 | 590 |

Totals: 5,581 pages, ~3.8M words (pdfplumber), ~8,000–8,500 chunks after the
chunking fix.

Year mapping: `*_2024_2025_*` is FY2025 (year ended 31 March 2025),
`*_2025_2026_*` is FY2026 (year ended 31 March 2026). The paper must use these
labels; calling the 2025-26 report "FY2025" would be wrong.

Why two years per company: the period-disambiguation bug (answering FY2026 with
FY2025 numbers) is one of the bugs fixed, and two consecutive reports make it
measurable rather than anecdotal.

Axis Bank is included because a bank does not report "revenue growth" the way
the other six do. It is the honesty test: the system should use the filing's own
line items, not force a schema.

Corpus manifest: `research/corpus_manifest.json`, one entry per file with
ticker, company, year, sector, sha256 and source URL. Source URLs are recorded
when the owner supplies them; the manifest is hashed into every run manifest.

---

## 4. Indexing

Measured on HUL FY2025 (236 pages):

| Step | Time |
|---|---|
| PDF extraction (pdfplumber, tables, headings) | 66 s |
| Chunking (560 chunks, 511.8 words avg) | 0.4 s |
| Embedding | 1.459 s/chunk (60-chunk sample) |

Projected for the corpus: ~20–25 min extraction, ~3.3 h embedding, ~4 h total.

`scripts/index_corpus.py`:

- reads `research/corpus_manifest.json`;
- upserts the company row (name, ticker, sector) with **no** financial rows;
- creates a `Filing` row per file with `filing_type=annual_report`,
  `filing_date=YYYY-03-31`, `year` from the manifest;
- runs `ETLTransformTask` with enrichment disabled (enrichment reads only the
  first 8,000 characters, i.e. the cover, so it buys nothing and costs a call
  per filing);
- is resumable per file and prints chunks and elapsed seconds per file;
- supports `--only TICKER`, `--replace`, `--dry-run`.

If embedding is too slow to run in one sitting, index per filing across
sessions; the script is idempotent because point ids are deterministic.

Alternative, if 4 hours is unacceptable: `EMBEDDING_PROVIDER=openai` with
`text-embedding-3-small` costs about $0.10 for the corpus and takes minutes, but
changes the embedding model and dimension (768 → 1536) and therefore the
paper's description of the retrieval stack. It is an option, not the default.

Pre-flight before the full index: index **one** company, then ask one question
about it and confirm the answer comes from the filing with a page citation.
Companies with no structured rows may cause the agent to refuse; find that on
one company, not on fourteen.

---

## 5. Token accounting

`ChatService.process_query` currently reports
`result["messages"][-1].response_metadata.token_usage.total_tokens`, which is the
last LLM call only. Sub-agent calls never appear in `result["messages"]`. The
stored 3.9k–5.8k per turn is an undercount.

Fix: a request-scoped usage collector, the same pattern as
`citation_collector`:

- `src/services/usage_collector.py` — `start_collection()`,
  `stop_collection()`, `record(call)` with a `ContextVar`;
- installed at the single choke point where every model is built
  (`src/llm/__init__.py`), so orchestrator, sub-agents and the compare summary
  cannot bypass it;
- each record: model, input tokens, output tokens, latency;
- `tokens_used` becomes the summed turn total; `usage` is also returned by
  `/chat/query` for the harness.

Old `chat_messages.tokens_used` values stay wrong. They are not backfilled,
because a guess would be worse than a gap.

---

## 6. Spend ledger and run manifest

`scripts/experiment.py` prices each turn from the recorded usage at
`$0.15/1M input`, `$0.60/1M output`, appends to `outputs/runs/ledger.jsonl`, and
refuses to start a batch that would cross the ceiling.

| Control | Value |
|---|---|
| Warn | $1.50 |
| Hard stop | $2.50 |
| Absolute ceiling | $2.90 |

The ledger survives restarts. A resumed run reads the ledger and refuses to
continue past the stop.

Run manifest (`outputs/runs/<run_id>/manifest.json`), written before the first
call:

- commit hash, timestamp, host, Python and package versions;
- provider, model, temperature, embedding model and dimension;
- sha256 of every prompt, agent, tool and chunking source file;
- corpus manifest hash, filing ids, Qdrant collection and point count;
- suite name, question set hash, seed;
- price table used.

Without this, a table cannot be attributed to a code version.

---

## 7. Record schema

One JSON object per turn, in `outputs/runs/<run_id>/turns.jsonl`:

```json
{
  "run_id": "m1-20261128-01",
  "suite": "m1",
  "question_id": "q0042",
  "company": "Hindustan Unilever",
  "ticker": "HINDUNILVR",
  "year": 2026,
  "question": "What revenue growth did Hindustan Unilever report in FY2026?",
  "route": "company_analysis",
  "tools": [{"name": "search_filings", "args": {"company_id": "...", "query": "...", "year": 2026}}],
  "sources": [{"page_number": 62, "page_end": 62, "section": "financial_review", "score": 0.74}],
  "answer": "...",
  "abstained": false,
  "latency_ms": 18240,
  "llm_calls": 4,
  "tokens_in": 15210,
  "tokens_out": 3902,
  "cost_usd": 0.0046,
  "error": null,
  "timestamp": "2026-11-28T10:12:31Z"
}
```

`scripts/analyse.py` turns these files into the tables (markdown + CSV), so the
paper tables are generated, never transcribed.

---

## 8. Question construction and gold

Questions are generated from the filings, not written by hand.

1. For each company-year, select chunks containing a numeric claim:
   currency (`₹`, `Rs`, `crore`, `lakh`), percentage, or per-share value.
2. Reject a candidate when its numeric value occurs more than once in that
   company-year corpus. Ambiguous gold is not gold.
3. Render a question from a template matched to the surrounding text:
   revenue, growth, margin, profit, dividend, capex, debt, headcount.
4. Gold = normalised value, the chunk's `page_number`/`page_end`, and the
   sentence used.

120 questions, stratified across the 14 filings, at least 6 per company.

Two extra sets:

- **period pairs** (about 20): the same question asked for FY2025 and FY2026 on
  the same company. Correct behaviour is two different values, each from the
  right filing.
- **no-filter controls** (about 20): the period-pair questions with the year
  omitted from the prompt. This measures period conflation directly.

Grading, automatic:

| Check | Rule |
|---|---|
| numeric match | normalise commas/₹/crore/lakh/%; relative tolerance 0.5% |
| page match | cited page within the gold chunk's `[page_number, page_end]` |
| citation present | answer contains a page reference |
| abstention | answer says it cannot find the figure, and the figure is absent |

An answer can pass numeric and fail page: that is a real distinction and is
reported separately.

---

## 9. Suites

### M1 — latency and tokens

The 120 Phase 2 runs, no extra cost. Report p50/p95 latency, tokens in/out,
cost per query, grouped by tier (single-filing lookup, period comparison,
multi-company, abstention). 5 warm-ups discarded. Provider and model stated in
the table caption.

### M2 — routing stability

Router-only calls (no sub-agent execution), ~300 runs: each of 30 base
questions rendered as original, paraphrase, typo, ticker-only, Hinglish.
Report top-1 route agreement with the original and the confusion matrix.

### M3 — retrieval

For each question with a unique gold chunk, check whether the gold chunk is in
the top-5 returned by `search_filings`. Report hit@1, hit@5, MRR@10. No LLM
call: this is an embedding-and-Qdrant measurement.

### M4 — failure taxonomy

Fault injection, most of it without an LLM: missing file, corrupt PDF, unknown
ticker, bad UUID, empty collection, Qdrant unreachable, embedding returns
zeros, provider returns an error, malformed tool JSON, company with no filing.
Report: detected / silent / wrong answer, per fault. This is where the bugs
fixed so far become a results table.

### N1 — ablation

A single ReAct agent with the same model, tools, prompts and 120 questions.
New code: `build_single_agent()` in `src/agents/`. Same harness, same manifest,
same grading. The comparison is multi-agent vs single-agent, not
multi-agent vs nothing.

### N2 — thematic co-movement (optional)

Seed theme labels (already in the demo corpus) regressed on 12 months of price
returns. Only if market data is reachable; otherwise omitted, not estimated.

---

## 10. Budget

At $0.15/1M input and $0.60/1M output, 20k tokens/turn (16k in / 4k out):

| Item | Runs | Tokens | Cost |
|---|---|---|---|
| Calibration | 10 | 0.20M | $0.05 |
| M1 + Phase 2 (same runs) | 120 | 2.40M | $0.58 |
| N1 single-agent | 120 | 0.96M | $0.23 |
| M2 router-only | 300 | 0.36M | $0.09 |
| M4 (LLM cases only) | 20 | 0.10M | $0.02 |
| **Base** | | **4.02M** | **$0.97** |

One full re-run of the expensive suites: +$0.81 → $1.78. A second would reach
$2.59, which is past the $2.50 stop; it is allowed only if the first re-run is
partial.

The 2.5M/day free allowance covers about 60% of the base run. Spread over two
days it costs nothing; in one session the overage is about $0.36.

Calibration decides the real number. If a turn costs more than 25k tokens, drop
Phase 2 to 80 questions and say so.

---

## 11. Run order

1. Token accounting + ledger + manifest.
2. `index_corpus.py`, then index one company and run the pre-flight question.
3. Index the remaining 13 filings (background, ~4 h).
4. Calibration: 10 mixed questions. Record measured tokens/turn.
5. Lock the question set and the budget from the measured number.
6. M3 (free) and M2 (cheap).
7. M1 + Phase 2 (same 120 runs).
8. N1.
9. M4.
10. `analyse.py`, then the tables.

Steps 1–2 do not depend on indexing; step 3 runs while steps 1–2 are finished
and before step 4.

---

## 12. Limitations to state in the paper

- Questions are generated from the same filings the system reads. This measures
  retrieval and attribution, not financial reasoning or world knowledge.
- Gold is a string match on a number and a page. It does not judge whether the
  explanation is sound.
- 7 companies, 7 sectors, 2 years. Not a representative sample of Indian
  filings, and not comparable to the paper's original 30-filing study.
- One provider (gpt-4o-mini) for recorded runs; embeddings are local. The
  zero-cost claim holds only for the `ollama` configuration and must be scoped
  that way.
- `has_red_flag` is always false when enrichment is disabled, so no red-flag
  claim is supported.
- Section labels are best-effort, derived from font size. Page numbers are the
  authoritative citation.
- No human evaluation. The original Table 5 cannot be reproduced and is
  replaced by the routing proxy (M2).

---

## 13. Stop conditions

- Ledger reaches $2.00 → finish the current batch, stop, report.
- Calibration above 25k tokens/turn → 80 questions.
- Indexing fails on more than two filings → index the rest, report the corpus
  as 5 companies, and adjust the question count.
- Qdrant or Postgres unavailable → stop; do not substitute synthetic data.
- A suite produces a result that contradicts a paper claim → report the
  measurement, change the claim, never the measurement.

---

## 14. Deliverables

Code:

- `src/services/usage_collector.py`
- `src/llm/__init__.py` (usage hook)
- `src/agents/single_agent.py` (N1 baseline)
- `scripts/index_corpus.py`
- `scripts/experiment.py`
- `scripts/analyse.py`
- `scripts/make_questions.py`
- `research/corpus_manifest.json`

Data:

- `outputs/runs/<run_id>/manifest.json`
- `outputs/runs/<run_id>/turns.jsonl`
- `outputs/runs/ledger.jsonl`
- generated tables in `outputs/tables/`

Tests: token accounting sums sub-agent calls, ledger refuses past the stop,
question generation rejects ambiguous gold, grading normalises ₹/crore/percent,
page match accepts a span, single-agent and multi-agent share the same tools.
