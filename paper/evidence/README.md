# Evidence provenance

This directory holds the per-question evidence behind the paper's accuracy
tables. Every CSV row is a projection of a turn record that a run wrote while
it was executing. No value in this directory was typed by hand, and no value
was reconstructed from a console summary.

The rule is one-way:

```
filing PDF  ->  index  ->  agent run  ->  turns.jsonl  ->  CSV in this directory
```

Never the other direction. The console transcript (`experiment_m1_02_output.txt`)
is a 9 KB summary of two runs; it contains no answers, sources or token counts,
so it cannot be the source of the per-turn records.

---

## 0. What was already in the repository, and what we added

The original codebase (first commit `8c8f56d`, 2026-02-28) is the application:
FastAPI backend, Next.js frontend, agents, provider adapters, ETL. It contains
**no measurement harness**.

Everything used to produce the numbers in this directory was added on
2026-11-28 in commit `f498b3f` ("statement-grounded question gold and Phase 2
measurement harness"):

| File | Role |
|---|---|
| `backend-ai/scripts/build_corpus_manifest.py` | hashes the 14 PDFs, counts pages |
| `backend-ai/scripts/index_corpus.py` | manifest-driven indexing into Qdrant |
| `backend-ai/scripts/make_questions.py` | reads statement pages, writes `questions.json` |
| `backend-ai/scripts/experiment.py` | runs M1/N1/M2/M3/M4, writes `turns.jsonl` |
| `backend-ai/scripts/analyse.py` | turns records into the paper's tables |
| `backend-ai/src/services/answer_grading.py` | numeric and page grading |
| `backend-ai/src/services/cost_ledger.py` | append-only USD ledger |
| `backend-ai/src/services/usage_collector.py` | token and model capture |
| `backend-ai/src/services/tool_collector.py` | tool-call capture |
| `backend-ai/src/agents/single_agent.py` | the N1 baseline |

`backend-ai/scripts/export_evidence.py` was added later in `a0ad0a7`.

So: the senior's repository did **not** have `experiment.py`. We wrote it, and
the same is true of `make_questions.py`, `analyse.py`, `answer_grading.py`,
`single_agent.py` and the ledger. The application code they call is the
original codebase.

---

## 1. Corpus: the actual NSE documents

Built by:

```bash
cd backend-ai
python scripts/build_corpus_manifest.py
```

Output: `research/corpus_manifest.json` (sha256
`26055c6ca29175fe2fbfef17cdf9eddc29dae7a8b869c6a981c28abdb6c6200c`).

Seven companies, two fiscal years, 14 annual reports, **5,581 pages**. Files
live in `reports_nse/` at the repository root.

| Ticker | FY | Pages | File | sha256 (first 16) |
|---|---:|---:|---|---|
| HINDUNILVR | 2025 | 236 | `AR_26462_HINDUNILVR_2024_2025_A_29052025214241.pdf` | `f53ee0747f42...` |
| AXISBANK | 2025 | 554 | `AR_26622_AXISBANK_2024_2025_A_27062025104637.pdf` | `894a3dee2ac5...` |
| SUNPHARMA | 2025 | 327 | `AR_26732_SUNPHARMA_2024_2025_A_04072025175058.pdf` | `abc0664bb0f8...` |
| ULTRACEMCO | 2025 | 293 | `AR_27126_ULTRACEMCO_2024_2025_A_28072025142546.pdf` | `b5fb2af7e350...` |
| IDEA | 2025 | 361 | `AR_27231_IDEA_2024_2025_A_01082025181937.pdf` | `f33568faa6eb...` |
| MARUTI | 2025 | 254 | `AR_27293_MARUTI_2024_2025_A_05082025210558.pdf` | `8fcda929069a...` |
| ONGC | 2025 | 709 | `AR_27347_ONGC_2024_2025_A_07082025205710.pdf` | `58c3ef2a4906...` |
| HINDUNILVR | 2026 | 246 | `AR_29330_HINDUNILVR_2025_2026_A_21643813_02062026215058.pdf` | `ab3842889a4d...` |
| AXISBANK | 2026 | 590 | `AR_29441_AXISBANK_2025_2026_A_11309490_25062026131025.pdf` | `979af812b14b...` |
| SUNPHARMA | 2026 | 345 | `AR_29590_SUNPHARMA_2025_2026_A_19925421_06072026185825.pdf` | `86edd0b8062c...` |
| ULTRACEMCO | 2026 | 327 | `AR_29978_ULTRACEMCO_2025_2026_A_20670730_24072026120407.pdf` | `45a82eb84512...` |
| IDEA | 2026 | 372 | `AR_30194_IDEA_2025_2026_A_7288659_04082026202915.pdf` | `cf1fd51c6829...` |
| ONGC | 2026 | 697 | `AR_30250_ONGC_2025_2026_A_16548337_07082026200935.pdf` | `7d7bd7e2d66d...` |
| MARUTI | 2026 | 270 | `AR_30271_MARUTI_2025_2026_A_19335803_08082026213212.pdf` | `74978030488f...` |

The full 64-character hashes are in `research/corpus_manifest.json`; the
indexer refuses a file whose hash has changed.

The demo companies (Reliance, TCS, HDFC Bank, Infosys) are deliberately
excluded. They have synthetic structured rows, and the benchmark companies have
none, so the only path to an answer is the filing.

---

## 2. Questions and gold

Built by:

```bash
python scripts/make_questions.py
```

Output: `research/questions.json`. No LLM, no Qdrant, no chunk cache. The
script opens each PDF with `pymupdf`, reads the Statement of Profit and Loss
using word coordinates (visual lines, year column pairs), and converts the
page's declared unit to crore (`1 crore = 10 million`).

| Set | Count | What it is |
|---|---:|---|
| `main` | 58 | revenue, net profit, basic EPS and their growth (21 derived) |
| `period_pairs` | 10 | the same metric asked for FY2025 and FY2026; a grouping of 20 main questions, not extra runs |
| `controls` | 10 | the pair questions with the year omitted |
| `abstention` | 7 | FY2019 revenue, one per company, which the corpus cannot answer |

Main-set composition: 46 standalone / 12 consolidated; 32 FY2025 / 26 FY2026;
revenue 14, net profit 12, EPS 11, revenue growth 11, net profit growth 10.
Twelve of the 70 possible company-year-metric cells are absent for a reason:
Vodafone Idea reports a loss (no profit, EPS or profit growth), HUL's FY2026 EPS
is printed twice (continuing and total operations), and five growth questions
are dropped because the later filing restates the comparative. The script
prints the real count; the set is not padded.

Each `main` entry carries:

| Field | Meaning |
|---|---|
| `gold_value` | the statement value in crore |
| `gold_values` | accepted values; adds the owners' share when the filing prints both total and attributable profit |
| `gold_unit` | `crore` |
| `gold_pages` | every page on which the extractor found the same metric, basis and value |
| `page_number` / `page_end` | the primary statement page span |
| `basis` | `standalone` or `consolidated` |
| `prior_value` | the comparative column, used for growth |
| `derived` | true for the 21 growth questions |

`gold_pages` is a set, not a single page. The extractor records a fact on every
page where the same row and value appear, so a highlights table that repeats the
statement figure is included (for example HUL FY2026 page 49 and Sun Pharma
FY2025 page 41). `page_match` accepts any page in that set that appears in the delivered answer, including the source list the API appends when the model writes no page. This
is deliberate and it makes the page metric lenient in a company-dependent way;
the paper states the definition rather than silently changing it.

---

## 3. Index

```bash
python scripts/index_corpus.py --dry-run
python scripts/index_corpus.py --recreate --only HINDUNILVR:FY2025   # pre-flight
python scripts/index_corpus.py                                        # the other 13
```

- Chunking: 512 words, 50-word overlap, section boundaries respected.
- Embeddings: OpenAI `text-embedding-3-small`, 1,536 dimensions, in Qdrant.
- Enrichment disabled: it reads only the first 8,000 characters and costs one
  chat call per filing, with no benchmark-relevant metadata.
- Result: **9,646 points** for the 14 filings, 21.0 minutes, **$0.157507**.
  HUL FY2025 was indexed in the pre-flight and skipped by the full pass, which
  is why the full pass reports 13 filings.

The collection is recreated after any embedding-dimension change. The indexer
is resumable: it skips a filing only when its row and point count both match.

---

## 4. Runs

All runs use `LLM_PROVIDER=openai`, `gpt-4o-mini`, temperature 0.3, and
`text-embedding-3-small` at 1,536 dimensions. Start the API on the port the
scripts expect:

```bash
uvicorn src.main:app --port 8001
```

| Run | Suite | What it measures | Commit | Turns | Spend | Status |
|---|---|---|---:|---:|---:|---|
| `calibration-03` | m1 | pre-flight, regraded offline | `9962057` | 10 | $0.062498 | 10/10 |
| `m1-01` | m1 | first full multi-agent pass | `9962057` | 75 | $0.343560 | superseded |
| `n1-01` | n1 | first single-agent pass (incomplete) | `9962057` | 42 | $0.175227 | superseded |
| `m1-02` | m1 | **multi-agent, quoted** | `29d89ea` | 75 | $0.424710 | 27/53 |
| `n1-02` | n1 | **single agent, quoted** | `29d89ea` | 75 | $0.382449 | 10/52 |
| `m3-03` | m3 | dense retrieval baseline, k=50 | `2adbc71` | 58 | — | hit@10 31.0% |
| `m3-04` | m3 | dense + BM25 rerank, k=10 | `9962057` | 58 | — | hit@10 58.6% |
| `m2-01` | m2 | router stability, 5 variants | `9962057` | 150 | $0.026123 | 100% agreement |
| `m2-02` | m2 | **route selection, 18 labelled prompts** | `5ebc5af` | 18 | $0.003653 | 10/15 in scope |
| `abst-pipe-strict` | m1 | **pipeline + strict line, abstention only** | `5ebc5af` | 7 | $0.035032 | 4/7 strict |
| `abst-single-weak` | n1 | **single agent without the line** | `5ebc5af` | 7 | $0.028288 | 3/4 usable, 3 failed |
| `abst-single-weak-retry` | n1 | **the three failed turns, re-run** | `7e9847b` | 3 | $0.016605 | 1 completed, 2 failed again |
| `m4-01` | m4 | fault injection | `40d8aa0` | 6 | — | 5/6 detected |

Commands for the quoted runs:

```bash
python scripts/experiment.py m1 --run-id m1-02
python scripts/experiment.py n1 --run-id n1-02
python scripts/experiment.py m3 --run-id m3-03 --k 50
python scripts/experiment.py m3 --run-id m3-04 --k 10
python scripts/experiment.py m2 --run-id m2-01 --base 30
python scripts/experiment.py m4 --run-id m4-01
python scripts/experiment.py m2 --run-id m2-02 --probe
python scripts/experiment.py m1 --run-id abst-pipe-strict \
    --only-suite abstention --prompt-variant strict --warmup 0
python scripts/experiment.py n1 --run-id abst-single-weak \
    --only-suite abstention --prompt-variant weak --warmup 0
```

`m1-02` and `n1-02` ran at commit `29d89ea` with `dirty: true`; the two dirty
files are untracked planning documents, not code. `m3-04` and `m2-01` ran at
`9962057`; `m3-03` at `2adbc71`; `m4-01` at `40d8aa0`; the three final runs at
`5ebc5af`, also `dirty: true` for the same untracked files.

Two records in `m2-02` need reading with their provenance:

- The run's manifest stores `question_set_sha256`
  `fba191a8aa1e9b2cfa3883f330aa2a77cdcecdc5cbc6672d2075c11a1c58c3c0`, the hash
  of `research/routing_probe.json` **as it was at run time**. The file was
  corrected afterwards: the three thematic prompts were labelled `thematic`
  while the sub-agent's registered name is `thematic-discovery`. The run record
  is unchanged, so `r17` still reads `match: no`; with the label corrected it is
  a hit. The paper reports both the raw 9/18 and the corrected 10/15.
- The three `doc-insight` prompts were sent with `upload_id=none`. The
  orchestrator prompt forbids routing to `doc-insight` without a document, so
  those three are excluded from the accuracy total rather than counted as
  misses.

`abst-single-weak` lost three of seven turns to HTTP 500 at 44–49 s. The retry
re-ran exactly those three: one completed and two failed again at 44–46 s. The
error strings are in `turns.jsonl` and in `paper/evidence/abstention_2x2.csv`;
the turns are counted as failed, not as abstentions. The failures were caused
by the agent reaching the recursion limit (50 graph steps), not by a transport
error.

The completed retry turn (a0002) says it was "unable to retrieve" the FY2019
figure and gives no number. That phrase was not in the grader's abstention list,
so the stored turn was graded as an answer. `abst-single-weak` and the retry are
regraded offline into `-regraded` copies, which the export reads; the answers
are unchanged and no model call is made.

The 75 turns are 5 warm-up turns plus 70 scored turns: 53 main (58 minus the 5
warm-up questions) + 10 controls + 7 abstention. `n1-02` has 52 measured main
turns because q0053 returned HTTP 500 after a ~41 s timeout; it is excluded
from the paired n=52 and reported separately.

Each run directory contains:

| File | Contents |
|---|---|
| `manifest.json` | commit, dirty flag, provider, model, temperature, embedding model/dimension, question-set sha256, per-source-file sha256, Qdrant point count, package versions, price table, grading rule |
| `turns.jsonl` | one JSON object per turn, appended with `fsync` as the turn completes |
| `summary.json` | run id, turn count, spend this run, ledger total, stop reason, finish time |

`turns.jsonl` is the primary record. It contains the full `answer`, `sources`
with page spans, `tools` called, `tokens_in/out`, `latency_ms`, `cost_usd`, and
the grade. The console summary contains none of those fields.

---

## 5. Grading

`backend-ai/src/services/answer_grading.py`:

- **Numeric match:** the answer contains a number within 0.5% of any value in
  `gold_values`. Unit words are normalised, including plurals (`crore`,
  `crores`, `lakh`, `million`, `billion`).
- **Page match:** the gold page appears anywhere in the delivered answer,
  including the source list the API appends when the model writes no page, and
  lies inside the span of any `gold_pages` entry. Ranges are expanded
  (`pages 492–493` covers both); a range longer than 20 pages is ignored as a
  typo.
- **Correct:** `numeric_match and page_match`.
- **Abstention:** the answer is checked for explicit not-found language, and the
  strict/hedged/answered split is computed by `analyse.py` from the answer text.
- **Derived questions:** the answer must state the growth percentage; the
  arithmetic is done with the `calculate` tool, not in prose.

Numeric tolerance is 0.005 (0.5%), recorded in every manifest.

---

## 6. Export

```bash
python scripts/export_evidence.py --out ../paper/evidence
```

Reads `outputs/runs/<run>/turns.jsonl` and writes four CSVs:

| File | Rows | Contents |
|---|---:|---|
| `m1-02_main.csv` | 53 | one row per measured main turn, multi-agent |
| `n1-02_main.csv` | 52 | one row per measured main turn, single agent |
| `ablation_pairs.csv` | 52 | the paired questions with both systems' grades |
| `abstention_2x2.csv` | 28 | all four abstention cells, with the error string and answer |

Fields for the first three: `question_id, ticker, metric, year, gold_value,
gold_unit, numeric_match, page_match, correct, abstained, latency_ms, cost_usd,
gold_pages, cited_pages, answer`. `cited_pages` is the page spans from the
turn's `sources`, deduplicated in order. The abstention CSV uses `run,
architecture, prompt, question_id, company, year, abstained, correct, error,
cost_usd, answer`, so a failed request keeps its error string instead of being
silently dropped.

The exporter makes no model calls and invents no values. It is a projection of
the records, and it can be re-run at any time.

---

## 7. Reproduce the aggregates

From the CSVs alone:

```bash
cd backend-ai
python - <<'PY'
import csv
def rows(p):
    with open(p) as f:
        return list(csv.DictReader(f))
m = rows("../paper/evidence/m1-02_main.csv")
n = rows("../paper/evidence/n1-02_main.csv")
a = rows("../paper/evidence/ablation_pairs.csv")
b = lambda x: x == "True"
print("m1", len(m), sum(b(r["correct"]) for r in m))
print("n1", len(n), sum(b(r["correct"]) for r in n))
print("paired", len(a),
      sum(b(r["multi_correct"]) and b(r["single_correct"]) for r in a),
      sum(b(r["multi_correct"]) and not b(r["single_correct"]) for r in a),
      sum(b(r["single_correct"]) and not b(r["multi_correct"]) for r in a))
PY
```

Expected: `m1 53 27`, `n1 52 10`, `paired 52 9 18 1`.

The same file carries `ticker`, so the company-level check in the paper's
limitations can be recomputed from it: the pipeline wins more paired
questions than it loses in all seven companies, and a two-sided sign test
over the seven gives p = 0.016.

The abstention 2×2:

```python
ab = rows("../paper/evidence/abstention_2x2.csv")
for run in ("m1-02", "abst-pipe-strict", "n1-02",
            "abst-single-weak-regraded", "abst-single-weak-retry-regraded"):
    cell = [r for r in ab if r["run"] == run]
    print(run, "strict", sum(b(r["correct"]) for r in cell),
          "failed", sum(1 for r in cell if r["error"]))
```

Expected: `m1-02 2`, `abst-pipe-strict 4`, `n1-02 7`,
`abst-single-weak-regraded 3` with `failed 2`,
`abst-single-weak-retry-regraded 1` with `failed 0`.

The full table bundle is regenerated by:

```bash
python scripts/analyse.py \
  --runs m3-03 m3-04 calibration-03-regraded m1-02 n1-02 m2-01 m2-02 m4-01 \
         abst-pipe-strict abst-single-weak-regraded abst-single-weak-retry-regraded \
  --out ../outputs/tables-final
```

`m3-03` must be in the list; an earlier bundle omitted it, so the paper quoted
the dense baseline without its row. `paper/tables/` is a copy of
`outputs/tables-final/`.

---

## 8. Budget

The ledger is the authority: `research/cost_ledger.jsonl`, 492 entries,
**$1.751407**.

| Kind | Stage | Calls | USD |
|---|---|---:|---:|
| chat | m1 | 186 | $0.952966 |
| chat | m2 | 168 | $0.029776 |
| chat | n1 | 124 | $0.611158 |
| embedding | index_corpus | 14 | $0.157507 |
| **total** | | **492** | **$1.751407** |

Warn at $1.50, hard stop at $2.50. The ledger crossed the warning during
`m1-02`; the owner approved the final phase, and no further paid run starts
without approval.

---

## 9. Known caveats carried by this evidence

- **q0053** (UltraTech FY2025 profit growth) is a reproducible ~41 s timeout:
  a miss in `m1-02`, HTTP 500 in `n1-02`, excluded from the paired n=52.
- **Abstention is now a measured 2×2**, not a disclosed confound: pipeline
  2/7 → 4/7 strict with the line, single 7/7 with it and 4/5 without. The
  single+weak cell has two HTTP 500s at 44–46 s, kept as failures, and one
  turn regraded from answered to strict after a missing phrase was added.
- **One route for accuracy:** all 150 `m2-01` calls routed to
  `company-analysis`; `m2-02` measures selection separately, 10/15 in-scope.
  The `m2-02` probe hash in the manifest predates the thematic label fix.
- **Page metric definition:** see the `gold_pages` note in Section 2.
- **`outputs/runs/` is gitignored.** The run records are paid artifacts and
  are not versioned; the CSVs in this directory are the audit trail.
