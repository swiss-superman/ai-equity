# Reproducing the Minerva results — agent guide

You are an automated coding agent (Claude Code, Codex, or similar). Your job is
to take the bundle `minerva-repro-2026-12-03.zip`, install whatever is missing,
run the measurements, and report whether the paper's numbers reproduce.

Work on a copy. Do not edit the recorded runs, `paper/evidence/`, `paper/tables/`
or the bundled ledger.

---

## 1. What is in the bundle

The zip is the repository working tree plus the data needed to re-run it:

| Path | Contents |
|---|---|
| `backend-ai/`, `frontend/`, `paper/`, `research/` | source, paper, questions, guides |
| `reports_nse/` | the **14 annual reports** used for every number (223 MB) |
| `outputs/runs/` | the **19 recorded runs** that produced the paper |
| `research/cost_ledger.jsonl` | the recorded ledger: 492 entries, \$1.751407 |
| `research/reproduce.sh` | the driver you will run |
| `AGENT_REPRODUCTION.md` | this file |

Not included, on purpose:

- `.git/` — history and size.
- `backend-ai/.env` — contains secrets. You will create one.
- `.venv/`, `node_modules/`, `__pycache__/`, `research/chunks/`, build output —
  machine-specific or rebuildable.

The PDFs are the exact files the recorded runs used. Their SHA-256 values are in
`research/corpus_manifest.json`. Do **not** download fresh filings: NSE PDFs get
re-issued and restated, and the hashes will not match.

## 2. Unpack and sanity-check

```bash
unzip -q minerva-repro-2026-12-03.zip -d minerva
cd minerva
chmod +x research/reproduce.sh

ls reports_nse/*.pdf | wc -l    # expect 14
ls outputs/runs | wc -l         # expect 19
```

If either count is wrong, stop and report that the bundle is incomplete.

## 3. Doctor: let the script tell you what to install

```bash
./research/reproduce.sh doctor
```

It prints `ok` and `MISSING` lines. Fix every `MISSING`, then run it again until
it ends with `Environment ready`.

| Missing line | What to do |
|---|---|
| `python ... older than 3.11` / `python not found` | Install Python 3.11+ (recorded: 3.14). |
| `curl not found` | `apt install curl` / `brew install curl`. |
| `docker not found` | Install Docker Engine + Compose v2: <https://docs.docker.com/engine/install/>. |
| `docker compose plugin not found` | `apt install docker-compose-plugin`, or install Docker Desktop. |
| `docker daemon is not running` | Start Docker Desktop, or `sudo systemctl start docker`. |
| `python packages missing: ...` | `cd backend-ai && python -m venv .venv && . .venv/bin/activate && pip install -r requirements.txt`. Then run the script with that venv active. |
| `OPENAI_API_KEY is empty` | The **owner** must supply a key in `backend-ai/.env`. Never print it. |
| `LLM_PROVIDER is not openai` | Set `LLM_PROVIDER=openai` in `backend-ai/.env`. |
| `EMBEDDING_PROVIDER is not openai` | Set `EMBEDDING_PROVIDER=openai`. |
| `EMBEDDING_DIM is not 1536` | Set `EMBEDDING_DIM=1536`. |
| `reports_nse/ has N PDFs` | You are using the wrong directory or a partial unzip. |

If `.env` is missing:

```bash
cp backend-ai/.env.reproduction.example backend-ai/.env
```

That file already has the recorded settings. Add the owner's key:

```
OPENAI_API_KEY=...
```

`doctor` does not start anything and spends nothing.

## 4. Preflight: start the services

```bash
./research/reproduce.sh preflight
```

This runs `docker compose up -d --wait`, which starts Postgres, Redis and Qdrant
and waits for their health checks. If `--wait` is unsupported, the script falls
back to `up -d` and polls Postgres. Check:

```bash
docker compose ps          # postgres, redis, qdrant: running/healthy
```

## 5. Budget rules

The reproduction records its spend in `research/cost_ledger.repro.jsonl`, not in
the bundled ledger. That file starts at zero, so the harness budget applies to
this reproduction alone. The recorded ledger stays untouched.

- Full reported path: about **\$1.08** — \$0.16 of embeddings, \$0.92 of chat.
  Allow about \$1.20 if a suite is retried.
- The harness warns at \$1.50 and hard-stops at \$2.50.
- **Ask the owner before the first paid step** (`index` or `runs`). Do not
  retry a paid step repeatedly to chase a number.

If a full attempt is left half-finished and you start again, use a new tag but
keep the same ledger, so the budget still counts both attempts:

```bash
RUN_TAG=repro-2 ./research/reproduce.sh runs
```

## 6. Run the reproduction

The short path, once the owner has approved the spend:

```bash
ASSUME_YES=1 ./research/reproduce.sh all
```

`ASSUME_YES=1` answers the confirmation prompts. The script still stops on any
command failure, starts the API itself before the runs, retries failed
abstention turns, stops the API afterwards, and prints the verification table.

The steps, if you prefer to run them one at a time:

| Step | Command | Time | Spend |
|---|---|---|---|
| index | `./research/reproduce.sh index` | ~21 min | ~\$0.16 |
| questions | `./research/reproduce.sh questions` | seconds | \$0 |
| runs | `./research/reproduce.sh runs` | 45–75 min | ~\$0.92 |
| retry | `./research/reproduce.sh retry` | 1–3 min | ~\$0.02 |
| verify | `./research/reproduce.sh verify` | seconds | \$0 |

`index` rebuilds the Qdrant collection at 1536 dimensions, indexes HUL FY2025
first, then asks you to confirm the other 13. `manifest` and `questions` are
skipped when the bundled files already match, so they do not dirty the tree.
With `ASSUME_YES=1` the manual page check after the HUL filing is skipped; the
page columns in `verify` will show a bad index.

Every run id is tagged: `m1-02-repro`, `n1-02-repro`, and so on. That keeps the
recorded runs intact. If the script reports a partial run, remove that
`outputs/runs/<id>` directory and re-run, or use a new tag:
`RUN_TAG=repro-2 ./research/reproduce.sh runs`.

If a step fails, read the message, fix the cause, and re-run only that step.
The script is resumable at suite boundaries: a completed run is skipped, and
the indexer also skips filings that are already indexed.

## 7. Read the verification table

`verify` rebuilds the tables from your tagged runs and prints:

```
metric                         paper      repro     delta
m1 main correct                27/53      ..        ..
m1 numeric                     71.7%      ..        ..
...
```

Acceptance bands. A few flipped questions are normal; the model is sampled at
temperature 0.3.

| Metric | Paper | Accept |
|---|---:|---|
| m1 main correct | 27/53 | 24–30 |
| m1 numeric | 71.7% | ±3 pp |
| m1 page | 54.7% | ±3 pp |
| n1 main correct | 10/52 | 8–13 |
| n1 numeric | 73.1% | ±3 pp, and close to m1 |
| paired multi-only | 18 | 15–21 |
| paired single-only | 1 | 0–3 |
| dense hit@10 | 31.0% | ±2 pp |
| reranked hit@10 | 58.6% | ±3 pp |
| reranked MRR@10 | 0.3219 | ±0.03 |
| m2-01 agreement | 150/150 | 150/150 |
| m2-02 raw agreement | 9/18 | 8–10 |
| m4 faults detected | 5/6 | 5/6 |
| abst pipeline/weak | 2/7 | 1–3 |
| abst pipeline/strict | 4/7 | 3–5 |
| abst single/weak | 4/7 | 3–5 |
| abst single/strict | 7/7 | 7/7 |

Treat these as failures, not noise:

- m1 main below 20/53, or n1 numeric far below m1 numeric.
- Reranked hit@10 below 40%, or no gap between dense and reranked.
- m1 page near 0, or the page gap between the architectures gone.
- Abstention single/strict below 6/7.

The retrieval rows are nearly deterministic: the same corpus and embedding model
should reproduce hit@10 and MRR closely. A large move there means a different
index (wrong PDFs, wrong dimension, partial index), not sampling.

## 8. If the single-agent abstention cell lost turns

The recorded cell had HTTP 500s at 44–49 s from the 50-step recursion limit.
They are counted as failures, not abstentions. If your `abst-single-weak-repro`
has errors, re-run only those turns:

```bash
./research/reproduce.sh retry
./research/reproduce.sh verify
```

`retry` reads the failed question ids and re-runs them with `--only-ids`. The
merged cell should then be near 4 strict / 2 failed.

## 9. Check the bundled records (optional, no spend)

To confirm the recorded runs still regenerate the paper's tables:

```bash
cd backend-ai
python scripts/analyse.py \
  --runs m3-03 m3-04 calibration-03-regraded m1-02 n1-02 m2-01 m2-02 m4-01 \
         abst-pipe-strict abst-single-weak-regraded abst-single-weak-retry-regraded \
  --out ../outputs/tables-archive

# paper/tables/ holds the Markdown tables; analyse.py also writes CSV.
for f in ../paper/tables/*.md; do
  diff "$f" "../outputs/tables-archive/$(basename "$f")" || exit 1
done
```

Expect no differences. Do **not** run `python scripts/export_evidence.py` with
its default output: it rewrites `paper/evidence/` from whatever runs are present.

## 10. Report back

Include:

1. The final `doctor` output.
2. The `verify` table, pasted verbatim.
3. The reproduction ledger total and entry count, from `backend-ai`:
   ```bash
   MINERVA_COST_LEDGER=../research/cost_ledger.repro.jsonl \
     python -c "from src.services import cost_ledger; print(cost_ledger.total())"
   ```
4. Wall-clock time for index and runs.
5. Any retries, failed turns, or deltas outside the acceptance bands.
6. Whether every `paper/tables/*.md` matched `outputs/tables-archive`.

Do not commit `.env`, `research/cost_ledger.repro*.jsonl`, or anything under
`outputs/`.

## 11. Troubleshooting

| Symptom | Cause and fix |
|---|---|
| `relation "companies" does not exist` | Schema missing. Run `./research/reproduce.sh schema`; the API normally does this at startup. |
| `partial run ... has turns but no summary.json` | A suite was interrupted. Remove that `outputs/runs/<id>` directory and re-run, or use `RUN_TAG=repro-2`. |
| `file changed since the manifest was built` | Wrong PDFs. Use the 14 files in the bundle. |
| `ModuleNotFoundError: No module named ...` | The venv is not active, or requirements are incomplete. Activate `backend-ai/.venv` and `pip install -r requirements.txt`. |
| `docker compose` says `unknown flag --wait` | Old Compose. The script falls back; upgrade to Compose v2 if it also fails. |
| API never answers `/api/v1/status` | Port 8001 is taken, or uvicorn failed. Check the traceback; stop the other process. |
| `401` / `invalid_api_key` | `.env` key is wrong or empty. |
| `429` | Rate limit. Wait, then re-run the failed step; spend is already in the ledger. |
| Qdrant point count is not 9,646 | Index incomplete or wrong dimension. `--recreate` rebuilds; check `EMBEDDING_DIM=1536`. |
| `BudgetExceeded` | The reproduction ledger is above \$2.50. Use a new ledger file and tag, and ask the owner. |
| `verify` says `no run m1-02-repro` | The runs step has not completed. Run it first. |

The script is safe to re-run at step boundaries. It skips a completed run,
stops on a partial one rather than mixing two attempts, and never touches the
bundled ledger.
