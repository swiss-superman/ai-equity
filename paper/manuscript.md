# Minerva: A Filing-Grounded Multi-Agent Assistant for Equity Research — A Measured Evaluation on NSE Annual Reports

**Authors:** Ashutosh Kumar, Sanchit Vijay, Shamanth M Hiremath, Chandrika Prasad  
**Affiliation:** M.S. Ramaiah Institute of Technology, Bengaluru, India  
**Status:** draft for internal review. Every number in this manuscript is produced by the harness in the repository; no value is estimated or carried over from an earlier version of the paper.

---

## Abstract

Equity research answers are only useful if the figure is right and the page is right. We present Minerva, a filing-grounded multi-agent assistant for Indian equity research, and a programmatic benchmark that measures both properties. The corpus is 14 NSE annual reports from seven companies for FY2025 and FY2026 (5,581 pages). Gold values and pages are read from the statement pages with word coordinates, not from analyst labels. The benchmark contains 58 answerable questions (21 of them derived growth questions, including 10 two-year pairs), 10 period controls and 7 abstention questions. On the 53 measured main questions the multi-agent pipeline answers 27 correctly (50.9%): 71.7% of answers contain the right number, and 54.7% carry the gold page. A single ReAct agent with the same model, tools and company prompt answers 10 of 52 (19.2%). On the 52 questions both systems answered, numeric accuracy is identical at 73.1%, and the 32.7-point gap is entirely page-level grounding (55.8% vs 23.1%; McNemar exact p = 0.0001). The pipeline's prose names a page in 5 of 53 answers and is never right; the page in its answer comes from a source list that code appends. The single agent names a page in 37 of 52 and is right in 6. Retrieval reaches hit@10 58.6% and MRR@10 0.322 after a BM25 rerank over the same 50 dense candidates, up from 31.0% and 0.137 with dense ranking alone. Routing is route-dependent: on a labelled probe the router reaches the intended specialist for 10 of 15 in-scope prompts, always for company, portfolio and news questions and never for comparison. A 2×2 test that varies the no-memory instruction as well as the architecture suggests the abstention gap is not explained by the prompt alone: the pipeline abstains strictly on 2/7 absent-year questions with the recorded prompt and 4/7 with the instruction, while the single agent abstains on 7/7 with the instruction and on 4 of the 5 it completed without it. The pipeline costs $0.0060 per main-set query on `gpt-4o-mini` with `text-embedding-3-small`; the full ledger, including indexing, is $1.75. The results show that orchestration improves which page reaches the answer, not the arithmetic, and that grounding remains the bottleneck.

**Keywords:** retrieval-augmented generation, multi-agent systems, financial question answering, citation grounding, Indian annual reports, evaluation

---

## 1. Introduction

An equity analyst reading an annual report does two things at once: extracts a number and records where it came from. A system that returns the right number with the wrong page is not trustworthy, because the reader cannot verify it without repeating the search. A system that returns a confident number with no page is worse. Most evaluations of language models on financial documents score the number and stop there. This paper treats the page as a first-class outcome.

The setting is Indian equity research. Annual reports filed with the National Stock Exchange (NSE) are long, visually dense, and inconsistent across companies: some print figures in crore, others in million; banks use a different income statement from manufacturers; a figure may appear on a highlights page, a financial-review page, a note, and the audited statement, with different definitions. The benchmark in this paper is built from the audited statement pages only, so a correct answer has a single defensible source.

We study a multi-agent pipeline against a single-agent baseline on the same questions, model, tools and company prompt. The pipeline is an orchestrator that delegates to specialist sub-agents; the baseline is one ReAct loop. The question is not whether a larger system can be built. The question is what the extra orchestration buys, measured on questions whose gold answers are extracted programmatically.

The answer is narrower than the original design assumed. Orchestration buys provenance, but not from the model: the statement page reaches the answer far more often because retrieval surfaces it and a code-generated source list carries it. The pipeline's own prose cites a page in only 5 of 53 answers and is never right. It does not buy arithmetic: numeric accuracy is identical. It also does not buy abstention: the single agent refuses absent-year questions more reliably than the pipeline. Retrieval, not reasoning, is the limiting factor: the gold statement page is in the top 10 for 58.6% of questions.

### 1.1 Contributions

1. **A programmatic benchmark for filing-grounded QA.** 58 answerable questions over 14 NSE annual reports (seven companies, FY2025 and FY2026, 5,581 pages), with gold values and pages read from statement pages using raw PDF word coordinates and converted to a common unit. The benchmark adds 10 period controls, 7 abstention questions and 10 two-year pairs, and reports the 12 questions that were dropped and why.
2. **A measured multi-agent vs single-agent comparison.** Same model (`gpt-4o-mini`), same tools, same company prompt, same question set. The pipeline is +32.7 percentage points overall (51.9% vs 19.2%, n = 52, McNemar p = 0.0001), but the gain is entirely page grounding as measured here: numeric accuracy is 73.1% for both, and the page advantage comes from the source list, not the prose (Section 7).
3. **A retrieval result with a controlled rerank.** Dense retrieval and dense-plus-BM25 reranking are compared over the same 50 candidates. Hit@10 rises from 31.0% to 58.6% and MRR@10 from 0.137 to 0.322 without reindexing or a second embedding call.
4. **A failure taxonomy and an abstention result that contradicts the expected direction.** Eleven of 26 misses contain the right number in some unit; ten of those do not carry the gold page, and one also mislabels the crore conversion. Four quote consolidated instead of standalone. A prompt × architecture 2×2 suggests the single agent abstains strictly on 7/7 absent-year questions against the pipeline's 2/7, and that giving the pipeline the same instruction raises it only to 4/7: the gap is not explained by the prompt alone.

### 1.2 Scope

This is an empirical systems paper, not a claim of state-of-the-art accuracy. It does not evaluate human experts, a causal event engine, GDELT feeds, or thematic co-movement. The specialist routes are exercised only by a route-selection probe on 18 prompts, not by the accuracy benchmark, whose questions are all about a single company's filing. Those components exist in earlier descriptions of the platform but are outside the measured scope, and the paper says so rather than reporting numbers for them.

---

## 2. Related Work

**Retrieval-augmented generation.** RAG combines a parametric language model with a non-parametric document index (Lewis et al., 2020). The pattern is now standard for knowledge-intensive tasks, and surveys document the design space of retrieval, reranking and generation (Gao et al., 2023). Our system follows the pattern but evaluates the retrieved page, not only the generated answer.

**Reasoning and tool use.** ReAct interleaves reasoning traces with tool calls (Yao et al., 2023); chain-of-thought prompting shows that intermediate steps improve multi-step reasoning (Wei et al., 2022). Minerva uses a ReAct-style loop in both the pipeline and the baseline, and adds a calculator tool so arithmetic is not performed in prose.

**Multi-agent systems.** Recent work composes multiple LLM agents with conversation or role assignment (Wu et al., 2023; Hong et al., 2023). The claimed benefits are specialisation and decomposition. The cost is coordination: more calls, more tokens, more latency. This paper measures that trade-off on a fixed task rather than assuming it.

**Financial QA.** FinQA, TAT-QA and ConvFinQA provide numerical reasoning benchmarks over financial documents (Chen et al., 2021; Zhu et al., 2021; Chen et al., 2022). FinBERT adapts pretrained language models to financial text (Yang et al., 2020). These benchmarks are mostly US filings and mostly answer-level. Our benchmark is Indian annual reports with page-level gold, and it grades the citation separately from the number.

**Lexical retrieval.** BM25 remains a strong sparse baseline (Robertson and Zaragoza, 2009). We use it as a reranker over dense candidates rather than as a second index, which keeps the comparison clean and avoids a second embedding pass.

**Evaluation of grounding.** RAGAS-style evaluation decomposes faithfulness, answer relevance and context relevance (Es et al., 2023). Our grading is simpler and stricter: a numeric match within 0.5%, and a page match against the statement page. The simplicity is deliberate; it is reproducible without a judge model.

---

## 3. System

### 3.1 Corpus and ingestion

The corpus is 14 annual reports from seven NSE-listed companies, two fiscal years each: FY2025 (year ended 31 March 2025) and FY2026 (year ended 31 March 2026). Table 1 lists the companies and page counts. The benchmark companies have no structured financial rows, so the only path to an answer is the filing.

**Table 1. Benchmark corpus.**

| Company | Ticker | Sector | FY2025 pages | FY2026 pages |
|---|---|---|---:|---:|
| ONGC | ONGC | Energy | 709 | 697 |
| Hindustan Unilever | HINDUNILVR | FMCG | 236 | 246 |
| Maruti Suzuki | MARUTI | Auto | 254 | 270 |
| Sun Pharmaceutical | SUNPHARMA | Pharma | 327 | 345 |
| UltraTech Cement | ULTRACEMCO | Materials | 293 | 327 |
| Vodafone Idea | IDEA | Telecom | 361 | 372 |
| Axis Bank | AXISBANK | Financials | 554 | 590 |
| **Total** | | | **2,734** | **2,847** |

The corpus is 5,581 pages. Each file is recorded in `research/corpus_manifest.json` with ticker, company, fiscal year, sector, page count and SHA-256. The manifest hash is written into every run manifest, so a table can be attributed to a corpus version.

Ingestion extracts text and tables with PyMuPDF/pdfplumber, splits on section boundaries, and chunks at 512 words with 50 words of overlap. Each chunk carries `company_id`, `ticker`, `filing_date`, `year`, `page_number`, `page_end`, `section` and a deterministic `chunk_id`. The deterministic ID makes re-indexing idempotent: a second run upserts the same points rather than duplicating them.

Embeddings are OpenAI `text-embedding-3-small` at 1,536 dimensions, stored in Qdrant. The full pass indexed 13 filings in 21.0 minutes; one filing (HUL FY2025) had already been indexed in a pre-flight and was skipped, giving 9,646 points for the 14 filings. Embedding spend was $0.1575. Enrichment was disabled during indexing: the enrichment step reads only the first 8,000 characters (the cover) and costs one model call per filing, so it adds cost without adding benchmark-relevant metadata.

### 3.2 Retrieval

Retrieval is two-stage. The dense stage embeds the query and returns `min(100, max(50, 5k))` candidates from Qdrant, filtered by `company_id` and, when the question names a year, by `year`. The rerank stage scores the same candidates with BM25 over the chunk text and returns the top `k`. There is no second index and no second embedding call, so the rerank comparison in Section 6.4 holds the candidate pool fixed.

Each hit returns the page span, filing date, section label, score and chunk ID. The page span is what the answer is expected to cite.

### 3.3 Agents and tools

The orchestrator is an LLM router built with LangGraph/deepagents. It delegates to six specialist sub-agents: company analysis, comparison, portfolio, news, document insight, and thematic discovery. The accuracy benchmark exercises only the company-analysis route, because every benchmark question is about one company's filing. A separate labelled probe measures whether the router can select the others (Section 6.5); the document route is excluded there, because the orchestrator prompt forbids selecting it when no document is in scope.

The company agent has six tools, and the orchestrator adds `resolve_company`:

- `resolve_company` (orchestrator): name or ticker to company UUID, with suffix stripping and a preference for the row that owns filings;
- `search_filings`: dense retrieval plus BM25 rerank, with `year` and `company_id` filters;
- `get_latest_financials`: quarterly structured data, used only for quarterly or latest questions;
- `calculate_ratios`: PE, PB, ROE, margins, leverage;
- `detect_risk_flags`: rule-based red flags;
- `get_recent_news`: headlines and sentiment;
- `calculate`: a safe arithmetic evaluator for growth rates and ratios.

The calculator is not decorative. Growth questions require dividing two retrieved figures; a prose division is hard to audit and was a source of wrong percentages in earlier runs. The agent is instructed to call `calculate` and report its output.

### 3.4 Grounding rules

The company prompt imposes four rules that matter for the evaluation:

1. **Filings first.** An annual-report question is answered from `search_filings`, not from the quarterly table. `get_latest_financials` is for quarterly or latest data, or a cross-check.
2. **Page citations.** Every filing-derived statement ends with `(page N)` or `(pages N–M)`, taken from the tool result.
3. **Unit conversion.** 1 crore = 10 million. A figure printed in million must be converted before it is labelled crore; the prompt gives worked examples (`1,519,001 million` is `151,900.1 crore`).
4. **Period provenance.** A figure carries the period returned by the tool. The agent may not write a period that is not in a tool result.

### 3.5 Single-agent baseline

The baseline is one ReAct agent with the same model, the same tools (the six company tools plus `resolve_company`) and the same company prompt appended. Its agent-level preamble is shorter: identify the company, resolve it, call the tools, answer only from tool results, and say so if a filing search returns nothing. It has no sub-agents. The run is bounded by a recursion limit of 50 graph steps, so a search that does not stop fails with an error instead of running without bound. The comparison therefore isolates orchestration, not tool access or model capability.

The baseline's preamble adds an explicit "do not answer from memory" line. The pipeline's company prompt says "never fabricate numbers" and "if search returns nothing, say so", which is weaker and less specific. This is a real difference between the two systems as configured, and it matters for the abstention result in Section 6.8. We report it rather than hiding it.

---

## 4. Benchmark

### 4.1 Gold extraction

Questions are generated from the filings, not written by hand. The generator reads the Statement of Profit and Loss with the PDF's word coordinates:

1. Keep only pages whose own title is the statement, not a highlights page or a note. Notes repeat row names with different definitions.
2. Group words into visual lines by y-coordinate and locate the current/prior year column pair from the header.
3. Read the cell under each column and the page's declared unit (`₹ crore`, `₹ million`, `Mn`), converting every money value to crore.
4. Match the row label (`Revenue from operations`, `Profit for the year`, `Basic earnings per share`), preferring the operating top line over total income and basic over diluted EPS.
5. Drop a metric when the statement states it twice with different values, or when the two years are not on a common basis. Drop a growth question when the later filing's comparative does not match the earlier filing's value, because a restatement gives two defensible answers.

Gold is the value (crore, per share, or percent), the page span on which it appears, and the row label. The page set is built from every page on which the extractor found the same metric, basis and value; it is not a single hand-picked page, and it can include a highlights table that repeats the statement figure. The generator's first attempt split cleaned text into sentences; because the cleaner collapses line breaks, two-column statements interleaved and an infographic's "₹1,000 Cr+ annual turnover" became "HUL revenue". That version was discarded. The coordinate-based reader is the version used here.

### 4.2 Question sets

**Table 2. Question sets.**

| Set | n | What it asks | Grading |
|---|---:|---|---|
| Main | 58 | Revenue, net profit, EPS, and their year-over-year growth, for a named company and year | Numeric within 0.5% and cited page matches the statement page |
| Derived (subset of main) | 21 | Growth rates computed from two statement figures | Numeric growth and page of the current-year statement |
| Period pairs (subset of main) | 10 pairs | The same metric for FY2025 and FY2026 | Both sides must be correct |
| Controls | 10 | The period-pair questions with the year omitted | A coherent single-period answer, correct page |
| Abstention | 7 | FY2019 revenue, which is not in the corpus | Says it cannot find the figure and gives no figure |

The 58 main questions are not the maximum 70 (7 companies × 2 years × 5 metrics). Twelve are missing for stated reasons: Vodafone Idea reports a loss in both years, so six profit, EPS and profit-growth questions are dropped; HUL's FY2026 EPS is stated twice, for continuing and total operations, so one is dropped; and five FY2026 growth questions are dropped because the comparative was restated (HUL revenue; Maruti revenue and profit; Sun revenue and profit). The count is reported as measured, not padded.

Table 3 gives the composition. Forty-six questions ask for standalone figures and 12 for consolidated: Axis Bank's total-income and profit questions and Vodafone Idea's revenue questions are consolidated, while Axis Bank's two EPS questions are standalone. Twenty-one questions are derived. FY2025 accounts for 32 questions and FY2026 for 26.

**Table 3. Main-question composition.**

| Dimension | Category | n |
|---|---|---:|
| Company | Axis Bank | 10 |
| | ONGC | 10 |
| | UltraTech Cement | 10 |
| | Hindustan Unilever | 8 |
| | Maruti Suzuki | 8 |
| | Sun Pharmaceutical | 8 |
| | Vodafone Idea | 4 |
| Metric | Revenue | 14 |
| | Net profit | 12 |
| | EPS | 11 |
| | Revenue growth | 11 |
| | Net-profit growth | 10 |
| Basis | Standalone | 46 |
| | Consolidated | 12 |
| Year | FY2025 | 32 |
| | FY2026 | 26 |
| Gold unit | Crore | 26 |
| | Percent | 21 |
| | Per share | 11 |

### 4.3 Grading

Grading is automatic and has three checks:

- **Numeric match.** Normalise commas, currency symbols, `crore`/`cr`, `million`, `lakh` and `%`; compare within a relative tolerance of 0.5%. For net profit, either total profit or profit attributable to owners is accepted, because the statements use both and the question does not distinguish them.
- **Page match.** The cited page must fall within one of the gold page spans. Those spans are every page on which the extractor found the same metric, basis and value, so a highlights table that repeats the statement figure is a valid page for that question; the set varies with the filing. A citation outside the set does not match even if the number happens to appear there.
- **Abstention.** The answer must say it cannot find the figure and must not give a figure. An answer that says "not found" and then supplies the latest year is recorded as hedged, not correct. The phrase list is literal; a stored run is re-graded offline when a phrase is found to be missing. One such case is reported here: "unable to retrieve" was absent from the list, and an answer that used it with no figure was re-graded from answered to strict. Re-grading reads the stored answer and makes no model call; the original run is kept and the regraded copy records its source.

An answer can pass numeric and fail page. That is a real distinction and is reported separately throughout.

### 4.4 Runs and cost control

All recorded runs use OpenAI `gpt-4o-mini` for chat and `text-embedding-3-small` for embeddings, at temperature 0.3. The run manifest records the commit, model, embedding dimension, corpus hash, question-set hash, package versions and price table. Every paid call is appended to a ledger.

The runs used in this paper are `m1-02` (multi-agent, 75 turns), `n1-02` (single agent, 75 turns), `m3-03` (dense retrieval baseline, 58 questions), `m3-04` (reranked retrieval, 58 questions), `m2-01` (routing stability, 150 calls), `m2-02` (route selection, 18 calls), `m4-01` (fault injection, 6 checks), and `abst-pipe-strict` / `abst-single-weak` (the two missing abstention cells, 7 turns each). `m1-02` and `n1-02` ran at commit `29d89ea`; `m3-04` and `m2-01` at `9962057`; `m3-03` at `2adbc71`; the three final runs at `f97c51e`. The five warm-up turns in each 75-turn run are the first five main questions and are excluded from accuracy and latency, leaving 53 measured main turns in `m1-02` and 52 in `n1-02` (one HTTP 500). The two abstention runs use the abstention suite only and no warm-up, so all 7 turns in each are measured.

The abstention 2×2 varies one instruction. The strict line — "if `search_filings` returns nothing, say so; do not answer from memory" — is defined once and appended to the company prompt for the pipeline, or included in the single agent's preamble. `m1-02` and `n1-02` are the `current` condition: pipeline without the line, single agent with it. `abst-pipe-strict` and `abst-single-weak` add the other two cells; `abst-single-weak-retry` re-ran the three turns that failed, and the cell is reported after an offline regrade of the one that completed. A test pins the sha256 of both default prompts, so the recorded cells cannot drift.

---

## 5. Experimental Setup

The evaluation asks four questions:

- **RQ1 (accuracy).** How often is the answer both numerically correct and correctly cited?
- **RQ2 (orchestration).** Does the multi-agent pipeline beat a single agent with the same model and tools, and on which component?
- **RQ3 (retrieval).** Is the gold statement page retrieved, and does a lexical rerank help?
- **RQ4 (behaviour).** How does the system behave on missing years, omitted years, injected faults, and when the router must choose among six specialists?

The main accuracy table reports numeric match, page match and joint correctness. The ablation pairs the two runs by `question_id` and uses an exact McNemar test on the discordant pairs. Retrieval is measured without a chat call: for each question, the harness checks whether the gold page and the printed gold value appear in the top `k`. Routing is measured with router-only calls, no sub-agent execution: stability on one route (`m2-01`) and selection across routes on labelled prompts (`m2-02`). Fault injection is in-process and does not call the chat model except where stated.

---

## 6. Results

### 6.1 Accuracy

**Table 4. Accuracy by suite, `m1-02` (multi-agent).**

| Suite | n | Numeric | Page | Joint correct | p50 (ms) | p95 (ms) |
|---|---:|---:|---:|---:|---:|---:|
| Main | 53 | 71.7% | 54.7% | **50.9%** | 18,620 | 38,384 |
| Control | 10 | 50.0% | 30.0% | 20.0% | 12,375 | 16,687 |
| Abstention | 7 | 0.0% | 0.0% | 28.6% | 21,393 | 29,182 |

The main set is 27/53. Numeric accuracy (71.7%) is 20.8 points higher than joint accuracy (50.9%) because eleven answers have the right number without the gold page (Section 7). The control set is weak: only 2/10 give a coherent single-period answer, and 5/10 match no figure at all. The abstention set is discussed in Section 6.8.

### 6.2 Accuracy by company and metric

**Table 5. Main accuracy by company, `m1-02`.**

| Ticker | Company | n | Correct |
|---|---|---:|---:|
| AXISBANK | Axis Bank | 5 | 100.0% |
| SUNPHARMA | Sun Pharmaceutical | 8 | 87.5% |
| ONGC | ONGC | 10 | 60.0% |
| IDEA | Vodafone Idea | 4 | 50.0% |
| ULTRACEMCO | UltraTech Cement | 10 | 30.0% |
| HINDUNILVR | Hindustan Unilever | 8 | 25.0% |
| MARUTI | Maruti Suzuki | 8 | 25.0% |

Axis Bank is 5/5, but most of its measured questions are consolidated-basis and its statement layout is simpler than the manufacturers'. UltraTech and Vodafone Idea improved sharply after the company-resolver fix: UltraTech moved from 0/9 completed in the previous run to 3/10, Vodafone Idea from 0/4 to 2/4. Before the fix, the model passed "UltraTech Cement Ltd" while the indexed row was "UltraTech Cement"; the name lookup missed, the fallback registered a second company with no filings, and the agent answered annual questions from a quarterly table.

**Table 6. Main accuracy by metric, `m1-02`.**

| Metric | n | Correct |
|---|---:|---:|
| EPS | 10 | 90.0% |
| Revenue growth | 10 | 50.0% |
| Net profit | 11 | 45.5% |
| Net-profit growth | 9 | 44.4% |
| Revenue | 13 | 30.8% |

EPS is the easiest metric: it is a single per-share row, and the statement prints it unambiguously. Revenue is the hardest: it is the row most often confused with total income, other income, or a segment, and it is the row most affected by the consolidated/standalone distinction. Derived growth questions inherit both figures' errors.

### 6.3 Multi-agent vs single-agent

**Table 7. Paired ablation, `m1-02` vs `n1-02`, main questions only.**

| Measure | Multi-agent | Single agent | Difference |
|---|---:|---:|---:|
| Joint correct | **51.9%** (27/52) | **19.2%** (10/52) | **+32.7 pp** |
| Numeric match | 73.1% (38/52) | 73.1% (38/52) | 0.0 pp |
| Page anywhere in the answer | 55.8% (29/52) | 23.1% (12/52) | +32.7 pp |
| Page in the model's prose | 0/52 | 6/52 | -6 |
| Tokens per turn | 37,155 | 34,121 | +3,034 |
| p50 latency | 18,534 ms | 8,884 ms | +9,650 ms |
| Cost per main-set query | $0.005962 | $0.005224 | +$0.000738 |

The paired contingency table is: both correct 9, multi-only 18, single-only 1, neither 24. The exact McNemar p-value is 0.0001. The questions are not fully independent; the company-level check is in Section 9.

The result is unambiguous about *where* the gain comes from. Numeric accuracy is identical: both systems find the same numbers at the same rate. The entire 32.7-point gap is page grounding, but the page does not come from the model's prose. The pipeline's prose names a page in 5 of 52 answers, none of them gold; the single agent's names one in 37 of 52 and is right in 6. The pipeline's page comes from the source list that code appends. The pipeline is 2.1× slower and costs 14% more per query, and it uses 9% more tokens. A reader who only needs the number would not benefit from the pipeline; a reader who needs to verify the number would.

The single agent's page accuracy is low even though it cites more: 37 of its 52 answers name a page, but only 6 name the gold one. The pipeline names a page in 5 of 52 answers, none of them gold; its page score comes from the source list, which lists the pages retrieved for the turn. Both systems receive the same company prompt, which requires a page citation for every filing-derived statement, but the single loop does not produce the same citation behaviour. This is a difference between the systems as configured, not a controlled test of citation instruction alone.

### 6.4 Retrieval and reranking

**Table 8. Retrieval on 58 main questions.**

| Run | Ranking | k | hit@1 | hit@5 | hit@10 | MRR@10 | Value in top-k | Gold page in top-k |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| m3-03 | Dense | 50 | 8.6% | 13.8% | 31.0% | 0.1374 | 81.1% | 62.1% |
| m3-04 | Dense + BM25 rerank | 10 | 15.5% | 55.2% | **58.6%** | **0.3219** | 75.7% | 53.4% |

The reranker operates on the same 50 dense candidates, so the hit@10 and MRR@10 comparison holds the candidate pool fixed. Hit@10 rises from 18/58 to 34/58 and MRR@10 more than doubles. The value and page columns are not comparable across rows because `k` differs: at k = 50 the dense run has more chances to include the value and the page.

The absolute retrieval number is the main limitation of the system. The gold statement page is in the top 10 for 34 of 58 questions (58.6%), and the printed gold value is in the top 10 for 28 of 37 numeric questions (75.7%). A perfect generator cannot exceed the retrieval ceiling. The rerank closes part of the gap but not all of it: 24 questions still have the gold page outside the top 10.

### 6.5 Routing: stability and selection

**Table 9. Router top-1 agreement, `m2-01`.**

| Variant | n | Agreement with original |
|---|---:|---:|
| Original | 30 | 100.0% |
| Paraphrase | 30 | 100.0% |
| Typo | 30 | 100.0% |
| Ticker-only | 30 | 100.0% |
| Hinglish | 30 | 100.0% |

All 150 calls routed to `company-analysis`. This measures stability within one route: the router does not change its mind when the question is paraphrased, misspelled, reduced to a ticker, or code-mixed with Hindi. It does not measure discrimination between routes, because every base question is a single-company filing question.

`m2-02` measures that separately. Eighteen prompts were written with an intended route before any call, three per specialist, and sent to the router alone with the six-route schema the running system exposes. The router's choice is read from the `task` call.

**Table 10. Route selection, `m2-02`.**

| Intended route | Prompts | Reached | What the router did instead |
|---|---:|---:|---|
| company-analysis | 3 | 3 | — |
| comparison | 3 | 0 | all three to `company-analysis` |
| portfolio | 3 | 3 | — |
| news-sentiment | 3 | 3 | — |
| thematic-discovery | 3 | 1 | two answered directly |
| doc-insight | 3 | — | not counted (no document in scope) |
| **In-scope total** | **15** | **10 (66.7%)** | |

Two design facts are part of the result. First, the three document prompts were sent with `upload_id=none`; the orchestrator prompt explicitly forbids routing to `doc-insight` in that case, so the router's direct answers were correct and the cell is excluded rather than scored as three misses. Second, the orchestrator's routing table lists five specialists and omits `thematic-discovery`, although the schema offers it; that omission is the likely reason two of the three thematic prompts were answered directly. The run as recorded scores 9/18, because the probe labelled the thematic route `thematic` while the registered sub-agent is `thematic-discovery`; `r17` did reach it. The raw per-route table is `paper/tables/m2-02_probe_by_route.md`.

The result is descriptive, not a population estimate: three prompts per route. It does show that the benchmark's 100% stability is not evidence of a general routing ability. Comparison questions — the one non-company route the benchmark could plausibly need — were never routed away from `company-analysis`, which is consistent with the company prompt carrying the analysis and the orchestrator preferring it whenever a company is named.

### 6.6 Fault injection

**Table 11. In-process fault checks, `m4-01`.**

| Fault | Detected | Silent | Wrong answer | Behaviour |
|---|---|---|---|---|
| Unknown ticker | yes | no | no | Returns "could not resolve"; instructs the agent to resolve first |
| Bad UUID | yes | no | no | Returns a resolution error |
| Missing file | yes | no | no | Returns no chunks |
| Corrupt PDF | yes | no | no | Returns no text |
| Embedding failure | yes | no | no | Raises on zero vectors |
| Company with no filing | n/a | no | no | Returns 0 hits, which is the correct result |

Five of the five faults that should raise are detected. The sixth check is an empty-result check: a company with no filing should return an empty list, not an error, and it does. No fault produced a silent wrong answer. This table is small, but it is the evidence that the system fails loudly on the paths the benchmark does not exercise.

### 6.7 Cost and latency

**Table 12. Recorded cost.**

| Item | Calls | USD |
|---|---:|---:|
| Chat (`gpt-4o-mini`) | 478 | 1.593900 |
| Embeddings (`text-embedding-3-small`) | 14 | 0.157507 |
| **Total ledger** | **492** | **1.751407** |

The total is $1.751407: $0.1575 for indexing, $0.9169 for the runs reported here, and $0.6770 for superseded and calibration runs that are not reported. The two accuracy runs alone cost $0.424710 (`m1-02`) and $0.382449 (`n1-02`); the final runs add $0.035032, $0.028288, $0.003653 and $0.016605 for the retry. On the main set, the pipeline costs $0.005962 per query and the single agent $0.005224; across all measured turns (including the cheaper controls and abstention questions) the run-level averages are $0.005561 and $0.004857.

The $0 claim sometimes attached to this project applies only to the `ollama` configuration, which was not used for the recorded results. Every number in this paper comes from the paid OpenAI configuration, and the ledger is the receipt.

Latency is reported in Table 4. The pipeline's p50 is 17.6 s over all measured turns and 18.6 s on the paired main set; the single agent's is 9.0 s and 8.9 s. The pipeline is roughly 2× slower, which is the cost of the orchestrator plus the specialist's tool loop.

### 6.8 Period controls and abstention

**Table 13. Control behaviour, `m1-02`.**

| n | Coherent single-period | One period only | Both periods | No figure | Year stated |
|---:|---:|---:|---:|---:|---:|
| 10 | 2 | 3 | 2 | 5 | 10 |

The controls ask the period-pair questions without a year. The intended behaviour is to pick one period, state it, and cite it. Only 2/10 do that. Three match one period but fail the page check; two match both periods, which is period conflation; five match no figure. All ten state a year, so the failure is not silence: the system commits to a period and then retrieves the wrong figure or the wrong page.

**Table 14. Abstention, prompt × architecture, 7 absent-year questions.**

| Architecture | Prompt | n | Strict abstention | Says not found, gives a figure | Answers instead | Request failed |
|---|---|---:|---:|---:|---:|---:|
| Pipeline | recorded (no line) | 7 | 2 | 2 | 3 | 0 |
| Pipeline | strict line | 7 | 4 | 2 | 1 | 0 |
| Single agent | no line | 7 | 4 | 1 | 0 | 2 |
| Single agent | strict line | 7 | **7** | 0 | 0 | 0 |

The 2×2 separates the architecture from the instruction. Giving the pipeline the single agent's "do not answer from memory" line raises strict abstention from 2/7 to 4/7, and halves the answers-instead cell from three to one. That is a real prompt effect, but it is not the whole gap: the single agent remains at or above the pipeline in both conditions (7/7 with the line, 4 of the 5 it completed without it), and the direction of the original inversion survives. At n = 7 per cell none of the four comparisons is significant (Fisher exact: pipeline 2/7 vs 4/7, p = 0.59; single 7/7 vs 4/5, p = 0.42; strict 4/7 vs 7/7, p = 0.19; weak 2/7 vs 4/5, p = 0.24). We therefore report the counts and do not claim an interaction.

The single-agent cell without the line is incomplete. Two of its seven requests returned HTTP 500 after 44–46 s, on both the first attempt and a retry of just those turns, and are recorded as failures, not as abstentions; the two strict runs had no such failure. The failures were caused by the agent reaching the recursion limit. The successful weak-prompt turns show the same mechanism: without the stop instruction the agent kept searching, reaching 15 model calls and 81,538 prompt tokens on one question against a median of 6 calls for the same seven questions with the line. Grading counts a failure as missing data, which is why the cell reads 4/5 rather than 4/7. The one turn that did complete on retry says it was "unable to retrieve" the FY2019 figure and gives no number; that wording was missing from the abstention phrase list, so the stored run graded it as an answer and the cell is reported after an offline regrade (Section 4.3).

The behaviour behind the pipeline's weaker abstention is visible in the answers. The pipeline's hedged answers say the requested year is not in the filings and then offer the latest quarter's revenue as context; the single agent with the line refuses and stops. The pipeline's extra agents do not add caution; they add a synthesis step that fills the silence.

---

## 7. Failure Analysis

The 26 main-set misses in `m1-02` were coded by reading the answer and the gold value. The coding is manual; the per-turn evidence is in `outputs/runs/m1-02/turns.jsonl`, and the coding is reproduced in `research/failure_taxonomy_m1-02.md`.

**Table 15. Failure taxonomy, 26 misses.**

| Bucket | n | Question ids | What went wrong |
|---|---:|---|---|
| Citation only (value right, page wrong) | 10 | q0013, q0016, q0021, q0022, q0023, q0026, q0046, q0055, q0057, q0058 | The figure matches the gold value, but the prose cites a financial-review, MD&A or cash-flow page instead of the statement page. |
| Basis (consolidated instead of standalone) | 4 | q0011, q0049, q0050, q0052 | The question says "standalone"; the answer quotes the consolidated statement. HUL 60,680 vs 61,469; UltraTech 75,955 vs 71,895; UltraTech PAT 6,039.64 vs 6,192.63; q0052 uses the same consolidated revenue pair. |
| Wrong line item or calculation | 6 | q0012, q0018, q0031, q0034, q0035, q0036 | q0012 subtracts current tax but not deferred tax (10,775 vs 10,644); q0018 uses FY2025 total comprehensive income (10,625) as FY2026 profit; the ONGC answers use a different revenue or profit line, and q0036 adds a 10× unit error. |
| Unit / scale | 2 | q0028, q0029 | Maruti prints ₹ million. q0028 converted 1,832,661 million to 18,326.61 crore (should be 183,266.1); q0029 called a crore figure million and divided by 10. |
| Retrieval / abstention failure | 4 | q0017, q0024, q0027, q0053 | Says the figure is not in the filings when it is (q0017, q0024, q0027); q0053 is the reproducible ~41 s timeout on UltraTech FY2025 profit growth. |

One answer is counted in two senses. q0028 prints the correct million figure, so the numeric check passes, but it also gives a wrong crore conversion and a wrong page. It is counted in the unit/scale row; the missing-page row counts the ten answers whose only defect is the page. That is why eleven answers contain the right number while the missing-page bucket has ten.

Three observations follow.

**Provenance is the dominant error.** Eleven of 26 misses contain the right number. Ten do not carry the gold page; q0028 also mislabels the crore conversion. The value is retrieved, but the gold page does not reach the answer. A reader who trusts the citation is misled even though the number is correct. This is why the paper reports numeric and page accuracy separately; a single accuracy number would hide the largest failure mode.

**Basis adherence is a model behaviour, not a retrieval failure.** The standalone qualifier is in the question, the answer repeats it, and the quoted figure is consolidated. The retriever returns both statements. The model chooses the wrong one. This is the kind of error that a better prompt or a stricter tool schema could reduce, and it is not fixed by more retrieval.

**Unit conversion remains fragile.** The prompt states 1 crore = 10 million and gives worked examples, yet two Maruti answers are off by 10×. ONGC's q0036 compounds a wrong line item with the same error. Two unit conventions in one corpus are a persistent source of silent wrongness, and a checker that validates the unit against the source page would be more reliable than a prompt instruction.

---

## 8. Discussion

### 8.1 Orchestration buys provenance, not arithmetic

The headline comparison is +32.7 points, but the decomposition is more useful than the headline. Both systems extract the same numbers at the same rate. The pipeline's advantage is that it cites the statement page. That is a real advantage for an analyst, and it is the reason to use the pipeline. It is not evidence that the pipeline reasons better about finance.

This matters for how multi-agent systems are sold. If the claim is "more agents, better answers", the measurement does not support it. If the claim is "more agents, more of the right pages reach the answer", it does, and the mechanism is retrieval plus a deterministic source list rather than better citation by the model. The second claim is narrower and more defensible.

### 8.2 Retrieval is the ceiling

The gold page is in the top 10 for 58.6% of questions. The generator cannot answer a question whose page was not retrieved, and the missing-page failures show that a value can be retrieved while its page never reaches the answer. The rerank is a large improvement (31.0% → 58.6% hit@10), but 24 questions remain outside the top 10. Before adding agents or prompts, the next investment should be retrieval: better chunking around statement tables, a table-aware index, or a query rewrite that names the statement row.

### 8.3 Abstention is not only a prompt problem

Equalising the instruction moves the pipeline but does not close the gap. With the same "do not answer from memory" line the pipeline abstains strictly on 4/7 and the single agent on 7/7; without it, the single agent abstains on 4 of the 5 questions it completed and the pipeline on 2/7. The original inversion was therefore not an artefact of the prompt difference, though the prompt explains two of the seven pipeline questions. This is the more useful finding: prompt and architecture both matter, and a paper that reported only the confounded comparison would have over-attributed the result to the prompt.

The practical lesson is that a pipeline needs an abstention policy at the synthesis step, not only at the retrieval step. Saying "the filing search returned nothing" and then offering the latest year is worse than saying nothing, because it looks like an answer. The same instruction that works in the single agent does not fully work in the pipeline, which suggests the synthesis step needs a structural guard, not a sentence.

The single-agent cell without the line also produced two server failures. A shorter prompt is not automatically a cheaper or more reliable system: without the stop instruction the agent searched longer and, on this small set, failed two of its seven requests on both the first attempt and a retry.

### 8.4 What would change the conclusion

The conclusion would change if a single agent with the same citation instruction matched the pipeline's page accuracy. It would also change if the pipeline's numeric accuracy were higher on a larger, harder set. Neither was observed here. The benchmark is small (53 measured main questions), and the 95% Wilson interval on 50.9% is 37.9%–63.9%; the paired test is strong because the comparison is within-question, but the absolute accuracy should not be read as a population estimate.

---

## 9. Limitations and Threats to Validity

- **Sample.** Seven companies, seven sectors, two years, one market. This is not a representative sample of Indian filings, and it is not comparable to the original paper's claimed 50-filing, 200-question benchmark. The companies were chosen to span sectors and statement layouts, not randomly.
- **Programmatic gold.** Gold is a string match on a number and a page, extracted from the statement. It does not judge whether the explanation is sound, whether the row is the most appropriate one for the question, or whether a different accounting basis would be defensible. The 0.5% tolerance and the page rule are strict but mechanical.
- **One model family.** All recorded runs use `gpt-4o-mini` and `text-embedding-3-small`. The results may not transfer to other models. The `ollama` configuration exists but was not used for these numbers.
- **One route for accuracy.** The accuracy benchmark exercises the company-analysis route only. Route selection is measured separately on 18 labelled prompts (Section 6.5): three per route, descriptive rather than a population estimate, with the document route excluded because it needs a document in scope.
- **Page matching is strict.** An answer that cites a financial-review page with the same figure is scored wrong. This is deliberate: the statement page is the auditable source. But it means the page accuracy understates how often the answer is *findable* in the filing.
- **Page counting includes the source list.** A page match counts the gold page anywhere in the delivered answer, including the list that code appends when the model writes no page. This rewards listing pages, so the prose and list rates are reported separately.
- **Paired questions are not independent.** Forty of the 52 come in 20 same-company, same-metric year pairs, and 18 are growth questions computed from the level values. McNemar treats the 52 as independent, so *p* = 0.0001 is optimistic. The direction does not rest on one cluster: the pipeline wins more questions than it loses in all seven companies, and a two-sided sign test over the seven gives *p* = 0.016.
- **Abstention is measured on seven questions.** The 2×2 has seven questions per cell, one cell has five completed turns, and no cell difference is significant. The direction is consistent across both prompt conditions, but the interaction is not estimated.
- **Two failed requests.** `abst-single-weak` lost two of seven turns to HTTP 500 at 44–46 s, on both the first attempt and a retry of just those turns. They are reported as missing, not as abstentions; the cause was the agent reaching the recursion limit.
- **One timeout.** q0053 (UltraTech FY2025 profit growth) takes ~41 s and returned a 500 in `n1-02`. It is excluded from the paired n = 52 and reported separately. It is a reliability defect, not a wrong answer.
- **No human evaluation.** The original paper's expert Likert table is not reproduced. There are no human labels in this benchmark, by design: the gold is programmatic.
- **No causal, GDELT or thematic evaluation.** Those components are outside the measured scope. The paper does not report numbers for them.
- **Paid configuration.** The recorded runs cost money. The $0 claim applies only to the `ollama` configuration, which was not used here.

---

## 10. Conclusion

Minerva is a filing-grounded multi-agent assistant for Indian equity research, evaluated on a programmatic benchmark of 58 questions over 14 NSE annual reports. The measured result is a decomposition: the multi-agent pipeline is far better at getting the gold page into the answer (55.8% vs 23.1%) and no better at extracting the right number (73.1% for both). The advantage is not in the prose: the pipeline's model names a page in 5 of 53 answers and is never right, while the single agent names one in 37 of 52 and is right in 6. On the 52 paired questions, joint accuracy is 51.9% for the pipeline and 19.2% for the single agent, a 32.7-point gap that is entirely page grounding as measured here. Retrieval is the ceiling: the gold page is in the top 10 for 58.6% of questions, and a BM25 rerank over the same dense candidates lifts hit@10 from 31.0% to 58.6%. The single agent abstains strictly on 7/7 absent-year questions; the pipeline on 2/7, rising to 4/7 when given the same instruction, so the gap is not explained by the prompt alone.

The practical conclusion is that orchestration is worth its 2× latency and 14% cost premium when the deliverable is a verifiable citation, and not when the deliverable is a number. The next system improvement should target retrieval and abstention policy, not more agents.

---

## Data and Code Availability

The repository contains the harness (`scripts/experiment.py`, `scripts/analyse.py`, `scripts/regrade_run.py`), the question set (`research/questions.json`), the corpus manifest (`research/corpus_manifest.json`), the failure coding (`research/failure_taxonomy_m1-02.md`), and the generated tables (`paper/tables/`). The full run records are written to `outputs/runs/`; the directory is a runtime output and is not versioned. `paper/evidence/` contains one CSV per measured main turn, the 52 paired ablation rows, and the 28 abstention turns, so the grades in this paper can be audited without re-running the model. Each run manifest records the commit, model, embedding dimension, corpus hash, question-set hash and price table. The tables in this manuscript are generated by `scripts/analyse.py`; they are not transcribed by hand.

The final run identifiers are `m1-02`, `n1-02`, `m3-03`, `m3-04`, `m2-01`, `m2-02`, `m4-01`, `abst-pipe-strict`, `abst-single-weak` and `abst-single-weak-retry`. `m1-01` and `n1-01` are superseded by the resolver and recursion fixes and are retained for audit, not quoted. `calibration-03` is quoted at 10/10 after a regrade; the stored run scored 7/10 before the plural-unit fix, and the regrade is recorded in `calibration-03-regraded`.

`paper/evidence/abstention_2x2.csv` holds all 28 abstention turns across the four cells, with the graded flag, the error string and the answer. `paper/evidence/README.md` records the provenance chain: the 14 filings and their sha256, the gold rules, the index, every run with its commit and spend, and the grading rules. It also records that the measurement harness itself was added to this repository for this study.

---

## References

- Brown, T., et al. (2020). Language Models are Few-Shot Learners. *NeurIPS*.
- Chen, Z., et al. (2021). FinQA: A Dataset of Numerical Reasoning over Financial Data. *EMNLP*.
- Chen, Z., et al. (2022). ConvFinQA: Exploring the Chain of Numerical Reasoning in Conversational Finance Question Answering. *EMNLP*.
- Es, S., et al. (2023). RAGAS: Automated Evaluation of Retrieval Augmented Generation. *arXiv:2309.15217*.
- Gao, Y., et al. (2023). Retrieval-Augmented Generation for Large Language Models: A Survey. *arXiv:2312.10997*.
- Hong, S., et al. (2023). MetaGPT: Meta Programming for a Multi-Agent Collaborative Framework. *ICLR 2024*.
- Lewis, P., et al. (2020). Retrieval-Augmented Generation for Knowledge-Intensive NLP Tasks. *NeurIPS*.
- Robertson, S., and Zaragoza, H. (2009). The Probabilistic Relevance Framework: BM25 and Beyond. *Foundations and Trends in Information Retrieval*, 3(4), 333–389.
- Vaswani, A., et al. (2017). Attention Is All You Need. *NeurIPS*.
- Wei, J., et al. (2022). Chain-of-Thought Prompting Elicits Reasoning in Large Language Models. *NeurIPS*.
- Wu, Q., et al. (2023). AutoGen: Enabling Next-Gen LLM Applications via Multi-Agent Conversation. *arXiv:2308.08155*.
- Yang, Y., et al. (2020). FinBERT: A Pretrained Language Model for Financial Communications. *arXiv:2006.08097*.
- Yao, S., et al. (2023). ReAct: Synergizing Reasoning and Acting in Language Models. *ICLR*.
- Zhu, F., et al. (2021). TAT-QA: A Question Answering Benchmark on a Hybrid of Tabular and Textual Content in Finance. *ACL*.

---

## Appendix A. Run Inventory

| Run | Suite | Agent | Turns | Measured main | Cost | Commit | Status |
|---|---|---|---:|---:|---:|---|---|
| calibration-03 | m1 | multi | 10 | 10 | $0.062498 | 9962057 | Regraded 10/10 |
| m1-02 | m1 | multi | 75 | 53 | $0.424710 | 29d89ea | Quoted |
| n1-02 | n1 | single | 75 | 52 | $0.382449 | 29d89ea | Quoted |
| m3-03 | m3 | — | 58 | 58 | — | 2adbc71 | Dense baseline |
| m3-04 | m3 | — | 58 | 58 | — | 9962057 | Quoted |
| m2-01 | m2 | router | 150 | 150 | — | 9962057 | Quoted with limitation |
| m2-02 | m2 | router | 18 | 18 | $0.003653 | 5ebc5af | Quoted, route selection |
| abst-pipe-strict | m1 | multi | 7 | 0 | $0.035032 | 5ebc5af | Quoted, 2×2 |
| abst-single-weak | n1 | single | 7 | 0 | $0.028288 | 5ebc5af | Quoted, 2 failures |
| abst-single-weak-retry | n1 | single | 3 | 0 | $0.016605 | 7e9847b | Quoted, merged into the cell |
| m4-01 | m4 | — | 6 | 6 | — | 40d8aa0 | Quoted |
| m1-01 | m1 | multi | 75 | 52 | $0.343560 | 9962057 | Superseded |
| n1-01 | n1 | single | 42 | 42 | $0.175227 | 9962057 | Superseded, incomplete |

---

## Appendix B. Per-Question Results

The per-question record is in `outputs/runs/m1-02/turns.jsonl` and `outputs/runs/n1-02/turns.jsonl`. Each record contains the question, answer, sources, matched values, page match, abstention flag, latency, tokens and cost. The analysis script joins the two runs by `question_id`; no per-question result is hand-edited.
