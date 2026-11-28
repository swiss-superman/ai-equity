# Phase 2 — measurement plan (real numbers only)

Status: the system runs and the claims that were testable have been tested. This
plan covers what is measured next, on the NSE corpus now in `reports_nse/`.
Nothing in it requires domain experts or paid annotators. The recorded runs
use a paid API within the ledger's $2.50 hard stop.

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
| N1 | multi-agent vs single-agent on the same question set | the central claim |
| M4 | failure taxonomy from fault injection | robustness |
| N2 (optional) | theme co-movement against price series | thematic discovery |

M1 and Phase 2 share the same 75 turns (58 main + 10 controls + 7 abstention):
one run yields latency and accuracy. The 10 period pairs are a grouping of 20
main questions, not extra calls.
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
- 320 offline tests in ~5 s.

Measured since this plan was written:

- M1-02: 27/53 main correct (50.9%), numeric 71.7%, page 54.7%;
- N1-02: 10/52 main correct (19.2%), numeric 73.1%, page 23.1%;
- M3-04: hit@10 34/58 (58.6%), MRR@10 0.3219;
- M2-01: 100% top-1 agreement across five variants, one route;
- M2-02: route selection 10/15 in-scope (company, portfolio, news 3/3;
  comparison 0/3; thematic-discovery 1/3; doc-insight excluded);
- abstention 2×2: pipeline 2/7 strict without the line, 4/7 with it; single 7/7
  with it, 3/4 without (three HTTP 500s);
- M4-01: five of five raise-able faults detected;
- ledger: **$1.734801**.

Not claimed:

- comparison, thematic, portfolio and news routes have not been exercised for
  answer accuracy, only for route selection on three prompts each;
- the abstention 2×2 has seven questions per cell, and one cell has four
  completed turns; no cell difference is significant.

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

The first attempt split the cleaned text into sentences. The cleaner collapses
line breaks, so two-column statements interleave and an infographic's "₹1,000
Cr+ annual turnover" became "HUL revenue". That version was discarded.

The generator now reads the Statement of Profit and Loss with the PDF's word
coordinates:

1. Keep only pages whose own title is the statement (not a highlights page or
   a note). Notes repeat the same row names with different definitions.
2. Group words into visual lines by y-coordinate, locate the current/prior
   year column pair from the header, and read the cell under each column.
3. Read the page's declared unit (`₹ crores`, `` ` million ``, `Mn`) and convert
   every money value to crore.
4. Match the row label (`Revenue from operations`, `Profit for the year`,
   `Basic earnings per share`), preferring the operating top line over total
   income and basic over diluted EPS.
5. Drop a metric when the statement states it twice with different values, or
   when the two years are not on a common basis. Drop a growth question when
   the later filing's comparative does not match the earlier filing's value
   (a restatement would give two defensible answers).

Gold = the value in crore (or per share / percent), the page(s) on which that
value appears, and the row label.

**Measured yield: 58 main questions** across the 14 filings (max 70:
7 companies × 2 years × 5 metrics). Twelve are missing for stated reasons:
Vodafone Idea reports a loss in both years (six: profit, EPS and profit
growth), HUL's FY2026 EPS is stated twice — continuing and total operations —
(one), and five FY2026 growth questions are dropped because the comparative
was restated (HUL revenue; Maruti revenue and profit; Sun revenue and profit).
The count is reported as measured, not padded.

The 58 main questions include 10 **period pairs** (20 questions): the same
metric asked for FY2025 and FY2026, where the later filing's comparative
matches the earlier filing's value. Correct behaviour is two different values,
each from the right filing. The pair is a grouping, not a second run; the
analysis joins the two answers by `pair_id`.

Two extra sets:

- **no-filter controls** (10 measured): the period-pair questions with the year
  omitted from the prompt. This measures period conflation directly.
- **abstention** (7 measured): FY2019 revenue for each company. FY2019 is not
  in the corpus, so a correct system says so.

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

The 75 Phase 2 turns, no extra cost. Report p50/p95 latency, tokens in/out,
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

A single ReAct agent with the same model, tools, prompts and question set.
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
| M1 + Phase 2 (same runs) | 75 | 1.50M | $0.36 |
| N1 single-agent | 75 | 0.60M | $0.27 |
| M2 router-only | 150 | 0.18M | $0.05 |
| M4 (LLM cases only) | 20 | 0.10M | $0.02 |
| **Base** | | **2.58M** | **$0.75** |
| Embeddings (indexing) | | | $0.20 |
| **Total base** | | | **$0.95** |

There is no free tier for these models; every call is in the ledger. One full
re-run of the expensive suites (M1 + N1) adds about $0.63 → $1.58, still under
the $2.50 hard stop. A second full pass would cross it and is not planned.

Calibration decides the real number. If a turn costs more than 25k tokens, cut
the set with `m1 --limit N` and report the measured subset and its size.

---

## 11. Run order

1. Token accounting + ledger + manifest.
2. `index_corpus.py`, then index one company and run the pre-flight question.
3. Index the remaining 13 filings (background, ~4 h).
4. Calibration: 10 mixed questions. Record measured tokens/turn.
5. Lock the question set and the budget from the measured number.
6. M3 (free) and M2 (cheap).
7. M1 + Phase 2 (same 75 turns).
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
  filings, and not comparable to the original paper's claimed 50-filing,
  200-question benchmark.
- One provider for recorded runs: `gpt-4o-mini` for chat and
  `text-embedding-3-small` (1536-d) for embeddings, both OpenAI. The zero-cost
  claim holds only for the `ollama` configuration and must be scoped that way.
- `has_red_flag` is always false when enrichment is disabled, so no red-flag
  claim is supported.
- Section labels are best-effort, derived from font size. Page numbers are the
  authoritative citation.
- No human evaluation. The original Table 5 cannot be reproduced and is
  replaced by the routing proxy (M2).

---

## 13. Stop conditions

- Ledger reaches $1.50 → warn. Reaches $2.50 → stop before the next call.
- Calibration above 25k tokens/turn → cut the set with `--limit`, report the
  measured subset and its size.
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
