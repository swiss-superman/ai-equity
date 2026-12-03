# Reproducing the measurements

How to rebuild the benchmark and re-run each measurement in the paper. The
commands are the ones that produced the recorded runs; the expected numbers are
what those runs reported.

If you only want to check the paper, you do not need any of this. The per-turn
answers and grades are in `paper/evidence/`, and the aggregates are in
`paper/tables/`. Re-running costs money and will not give identical numbers,
because the model is not deterministic.

## 0. What you need

- The 14 annual reports in `reports_nse/`. They are public NSE filings; the file
  names and SHA-256 are in `research/corpus_manifest.json`.
- Python 3.11+ (recorded: 3.14) with `backend-ai/requirements.txt` installed in
  a virtual environment.
- Postgres, Redis and Qdrant: `docker compose up -d --wait` (or `up -d` and
  wait for the health checks).
- An OpenAI key in `backend-ai/.env`, with `LLM_PROVIDER=openai` and
  `EMBEDDING_PROVIDER=openai`. The file `backend-ai/.env.reproduction.example`
  has the recorded settings; copy it to `backend-ai/.env` and add the key.

`research/reproduce.sh` runs the same commands step by step and adds a
`doctor` check, tagged run ids and a `verify` comparison. It is optional: the
commands below are the reference. Early on, run:

```bash
./research/reproduce.sh doctor
```

It prints what is missing and how to install it, and starts nothing.

Then create the tables once:

```bash
python -c "from src.db.database import init_db; init_db()"
```

The API creates them at startup, but indexing runs before the API, so a fresh
Postgres volume has no `companies` table and the indexer fails with
`relation "companies" does not exist`. `init_db()` creates any missing tables
from the SQLAlchemy models; it is idempotent and makes no model call.

Recorded versions: `gpt-4o-mini` for chat, `text-embedding-3-small` at 1536
dimensions for embeddings, LangGraph 1.2.24, deepagents 0.7.42, qdrant-client
1.20.0. All commands below run from `backend-ai/`.

The zero-cost local path (`LLM_PROVIDER=ollama`) exists in the code but was not
used for any recorded number.

## 1. Build the corpus manifest

```bash
python scripts/build_corpus_manifest.py
```

Writes `research/corpus_manifest.json`: 14 filings, 7 companies, 5,581 pages,
one SHA-256 per file. The indexer refuses a file whose hash changed, so a
different PDF will not silently reuse the old vectors.

## 2. Index the corpus

One company first, to prove the pipeline end to end:

```bash
python scripts/index_corpus.py --dry-run
python scripts/index_corpus.py --recreate --only HINDUNILVR:FY2025
```

`--recreate` drops and recreates the collection at the configured dimension.
Expect about 236 pages, roughly 560 chunks and $0.008 of embedding spend on HUL
FY2025. Then ask one question through the API and check that the answer cites a
page. If it does not, stop.

Then the rest:

```bash
python scripts/index_corpus.py
```

Resumable per filing: a filing already indexed with the same model and
dimension is skipped. Recorded total: 9,646 points, $0.1575, about 21 minutes.

## 3. Generate the questions

```bash
python scripts/make_questions.py
```

No model, no Qdrant. It reads the Statement of Profit and Loss with PDF word
coordinates, converts each page's declared unit to crore, and writes
`research/questions.json`.

Expected sets: 58 main (21 derived), 10 period pairs, 10 controls, 7 abstention.
The pairs group 20 of the main questions; they are not extra turns. Twelve of
the 70 possible company-year-metric cells are absent for stated reasons, not by
accident. The script prints the real count.

## 4. Start the API

```bash
uvicorn src.main:app --port 8001
```

The experiment scripts call the HTTP API, not the agents directly, so the API
must be up for every run below.

## 5. Run the suites

| Run id | Command | What it measures | Recorded result | Spend |
|---|---|---|---|---|
| `m1-02` | `python scripts/experiment.py m1 --run-id m1-02` | Multi-agent accuracy on 58 main, 10 controls, 7 abstention. | 27/53 main (50.9%); numeric 71.7%, page 54.7%. | $0.424710 |
| `n1-02` | `python scripts/experiment.py n1 --run-id n1-02` | Single agent, same model, tools and prompt. | 10/52 (19.2%); numeric 73.1%, page 23.1%. | $0.382449 |
| `m3-03` | `python scripts/experiment.py m3 --run-id m3-03` | Dense retrieval only, depth 50, no chat call. | hit@10 31.0%, MRR@10 0.1374. | $0 |
| `m3-04` | `python scripts/experiment.py m3 --run-id m3-04` | Same 50 candidates, BM25 rerank. | hit@10 58.6% (34/58), MRR@10 0.3219. | $0 |
| `m2-01` | `python scripts/experiment.py m2 --run-id m2-01` | Router stability: 30 questions, five rewrites each. | 150/150 to company analysis. | small |
| `m2-02` | `python scripts/experiment.py m2 --run-id m2-02 --probe` | Route selection on 18 labelled prompts. | 10/15 in scope; raw 9/18. | $0.003653 |
| `m4-01` | `python scripts/experiment.py m4 --run-id m4-01` | Six injected faults. | 5 of 6 detected; no-filing returns an empty result. | small |
| `abst-pipe-strict` | `python scripts/experiment.py m1 --run-id abst-pipe-strict --only-suite abstention --prompt-variant strict --warmup 0` | Pipeline with the no-memory line. | 4 strict / 2 hedged / 1 answered. | $0.035032 |
| `abst-single-weak` | `python scripts/experiment.py n1 --run-id abst-single-weak --only-suite abstention --prompt-variant weak --warmup 0` | Single agent without the line. | 3 strict / 1 hedged / 3 failed; after the retry below, 4 / 1 / 2. | $0.028288 |

The pipeline without the line (2/7 strict) is the abstention suite inside
`m1-02`; the single agent with the line (7/7) is inside `n1-02`. Those two runs
supply the other two cells of the 2x2, which is why the two commands above are
the only extra abstention runs.

`--warmup 0` is required for the abstention-only runs: the default warm-up is
five main questions and would spend on the wrong suite.

The `--only-ids` flag re-runs single turns, for example after a failure:

```bash
python scripts/experiment.py n1 --run-id abst-single-weak-retry \
    --only-suite abstention --only-ids a0002,a0004,a0006 \
    --prompt-variant weak --warmup 0
```

That is how the three failed turns in `abst-single-weak` were retried:
`a0002` succeeded; `a0004` and `a0006` failed again, because the agent reached
the recursion limit of 50 graph steps. The retry is recorded and the two
remaining failures are not counted as abstentions.

## 6. Rebuild the tables and the evidence

```bash
python scripts/analyse.py \
  --runs m3-03 m3-04 calibration-03-regraded m1-02 n1-02 m2-01 m2-02 m4-01 \
         abst-pipe-strict abst-single-weak-regraded abst-single-weak-retry-regraded \
  --out ../outputs/tables-final
python scripts/export_evidence.py
```

`analyse.py` writes the tables; `export_evidence.py` writes the four CSVs in
`paper/evidence/` from the run records. Copy the tables you need into
`paper/tables/` if you want them in the paper's directory.

## 7. Re-grade a stored run

If the grading rules change, a stored run can be re-graded without spending:

```bash
python scripts/regrade_run.py m1-02
```

This is what produced `calibration-03-regraded` and the `-regraded` abstention
directories. `analyse.py` and `export_evidence.py` read the regraded copy and
do not double count the original.

## 8. Budget

Every paid call is appended to `research/cost_ledger.jsonl`. The ledger, not the
process, is the authority:

```bash
python - <<'PY'
from src.services import cost_ledger
print(cost_ledger.total())
PY
```

The suites refuse to cross `--budget` (default $2.50) and warn at `--warn-at`
(default $1.50). The recorded total for everything in the paper is **$1.751407**
over 492 entries, including $0.1575 of embeddings. The reported suites alone
cost $0.9169 of chat, so a reproduction that runs only them spends about
**$1.08** plus any retries.

`research/reproduce.sh` writes its spend to
`research/cost_ledger.repro.jsonl` instead, so a reproduction starts from zero
and the bundled ledger stays byte-identical. Override the file with
`MINERVA_COST_LEDGER=/path/to/ledger.jsonl`.

## 9. What will not match exactly

- **The model is not deterministic.** Temperature is 0.3, and the API is not
  seeded. A re-run gives similar, not identical, answers. The paper reports the
  recorded runs, not a best-of-n.
- **Model aliases move.** The recorded runs used a dated alias
  (`gpt-4o-mini-2024-07-18`). A newer alias may answer differently.
- **One question times out.** `q0053` (UltraTech FY2025 profit growth) took about
  41 s and failed in `n1-02`. It is excluded from the paired comparison, leaving
  n=52.
- **The abstention cells are small.** Seven questions each, and one cell has
  five completed turns. Differences between cells are not significant.
- **The run manifests are the check.** Each `outputs/runs/<run-id>/manifest.json`
  records the commit, the model, the embedding dimension, the corpus and
  question hashes, the package versions and the price table. If any of those
  differ, the new run is not the same measurement.

## 10. Where the recorded artifacts are

- Run records: `outputs/runs/` (not in git; the `minerva-repro-2026-12-03.zip`
  bundle in the repository root has them, with the filings and the code).
- Per-turn evidence: `paper/evidence/` (in git).
- Aggregate tables: `paper/tables/` (in git).
- Spend: `research/cost_ledger.jsonl` (in git).
- The paper: `paper/minerva_ieee.tex` and `paper/manuscript.md`.
