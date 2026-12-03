#!/usr/bin/env sh
#
# Reproduce the measurements in paper/minerva_ieee.tex.
# Mirrors research/REPRODUCE.md, one function per section.
#
#   ./reproduce.sh              # everything, asking before each paid block
#   ./reproduce.sh index        # a single step
#   ./reproduce.sh --help
#
# Steps: doctor preflight schema manifest index questions api runs retry
#        analyse verify regrade ledger
#
# Full reproduction costs about $1.10 on the OpenAI API.
# Nothing is spent without a confirmation prompt. For an agent, set
# ASSUME_YES=1 to skip the prompts after the budget has been approved.
#
# Runs are tagged (default "repro"), so they never collide with the recorded
# runs: m1-02-repro, n1-02-repro, ... Override with RUN_TAG=my-tag.

set -eu

REPO_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
BACKEND="$REPO_ROOT/backend-ai"
TABLES_OUT="$REPO_ROOT/outputs/tables-repro"
RUN_TAG="${RUN_TAG:-repro}"
REPRO_LEDGER="$REPO_ROOT/research/cost_ledger.repro.jsonl"
# A reproduction records its spend separately, so the bundled 492-entry ledger
# stays byte-identical and the $2.50 budget check starts from zero.
export MINERVA_COST_LEDGER="${MINERVA_COST_LEDGER:-$REPRO_LEDGER}"
API_PID=""

cd "$BACKEND"

# Prefer the project virtualenv when it exists and its dependencies import,
# so an agent can create it once and then run the script without activating it
# in every shell. A broken venv is ignored, and doctor reports what is missing.
if [ -x "$BACKEND/.venv/bin/python" ] && \
   "$BACKEND/.venv/bin/python" -c 'import fitz, sqlalchemy, psycopg, qdrant_client, fastapi, redis, openai, pydantic_settings' >/dev/null 2>&1; then
  PATH="$BACKEND/.venv/bin:$PATH"
  export PATH
fi

say()  { printf '\n\033[1m==> %s\033[0m\n' "$*"; }
note() { printf '    %s\n' "$*"; }
die()  { printf 'error: %s\n' "$*" >&2; exit 1; }

# Run ids are "<recorded id>-<tag>". The recorded id is the one the paper
# quotes; the tag keeps a reproduction separate from the original records.
rid() { printf '%s-%s' "$1" "$RUN_TAG"; }

cleanup() {
  if [ -n "$API_PID" ] && kill -0 "$API_PID" 2>/dev/null; then
    say "Stopping the API (pid $API_PID)"
    kill "$API_PID" 2>/dev/null || true
    wait "$API_PID" 2>/dev/null || true
  fi
}
trap cleanup EXIT

confirm() {
  if [ "${ASSUME_YES:-0}" = "1" ]; then
    note "auto-confirmed: $1"
    return 0
  fi
  printf '    %s [y/N] ' "$1"
  read -r reply || die "aborted (no input); set ASSUME_YES=1 for unattended use"
  case "$reply" in y|Y|yes) ;; *) die "aborted" ;; esac
}

pause() {
  if [ "${ASSUME_YES:-0}" = "1" ]; then
    note "auto-continued (ASSUME_YES=1): $1"
    return 0
  fi
  printf '    %s ' "$1"
  read -r _ || die "aborted (no input)"
}

# ---------------------------------------------------------------- steps

PROBLEMS=0
problem() { printf '    MISSING  %s\n' "$*"; PROBLEMS=$((PROBLEMS + 1)); }
ok()      { printf '    ok       %s\n' "$*"; }

step_doctor() {
  say "Doctor: check the toolchain and print what to install"
  PROBLEMS=0

  if command -v python >/dev/null 2>&1; then
    if python -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)'; then
      ok "python $(python -c 'import platform; print(platform.python_version())')"
    else
      problem "python $(python -c 'import platform; print(platform.python_version())') is older than 3.11; install 3.11+ (recorded: 3.14)"
    fi
  else
    problem "python not found; install Python 3.11+ (recorded: 3.14)"
  fi

  if command -v curl >/dev/null 2>&1; then
    ok "curl"
  else
    problem "curl not found; install curl (apt install curl / brew install curl)"
  fi

  if command -v docker >/dev/null 2>&1; then
    if docker compose version >/dev/null 2>&1; then
      ok "docker compose"
    else
      problem "docker compose plugin not found; install Docker Compose v2 (apt install docker-compose-plugin, or Docker Desktop)"
    fi
    if docker info >/dev/null 2>&1; then
      ok "docker daemon"
    else
      problem "docker daemon is not running; start Docker Desktop or: sudo systemctl start docker"
    fi
  else
    problem "docker not found; install Docker Engine and the compose plugin (https://docs.docker.com/engine/install/)"
  fi

  if command -v python >/dev/null 2>&1; then
    missing=$(python - <<'PY'
import contextlib
import io
import warnings

warnings.filterwarnings("ignore")

modules = [
    ("fitz", "pymupdf"),
    ("sqlalchemy", "sqlalchemy"),
    ("psycopg", "psycopg[binary]"),
    ("qdrant_client", "qdrant-client"),
    ("fastapi", "fastapi"),
    ("uvicorn", "uvicorn"),
    ("redis", "redis"),
    ("openai", "openai"),
    ("pydantic_settings", "pydantic-settings"),
]
bad = []
for module, package in modules:
    try:
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            __import__(module)
    except Exception:
        bad.append(package)
print(", ".join(bad))
PY
)
    if [ -n "$missing" ]; then
      problem "python packages missing: $missing; run: cd backend-ai && python -m venv .venv && . .venv/bin/activate && pip install -r requirements.txt"
    else
      ok "python packages"
    fi
  fi

  if [ -f .env ]; then
    if grep -q '^OPENAI_API_KEY=..*' .env; then
      ok "OPENAI_API_KEY is set"
    else
      problem "OPENAI_API_KEY is empty in backend-ai/.env; the owner must supply a key, then rerun"
    fi
    if grep -q '^LLM_PROVIDER=openai' .env; then
      ok "LLM_PROVIDER=openai"
    else
      problem "LLM_PROVIDER is not openai in backend-ai/.env; set LLM_PROVIDER=openai"
    fi
    if grep -q '^EMBEDDING_PROVIDER=openai' .env; then
      ok "EMBEDDING_PROVIDER=openai"
    else
      problem "EMBEDDING_PROVIDER is not openai in backend-ai/.env; set EMBEDDING_PROVIDER=openai"
    fi
    if grep -q '^EMBEDDING_DIM=1536' .env; then
      ok "EMBEDDING_DIM=1536"
    else
      problem "EMBEDDING_DIM is not 1536 in backend-ai/.env; the recorded index is 1536-dimensional"
    fi
  else
    problem "backend-ai/.env is missing; cp .env.reproduction.example .env and add the OpenAI key"
  fi

  pdfs=$(ls "$REPO_ROOT"/reports_nse/*.pdf 2>/dev/null | wc -l | tr -d ' ')
  if [ "$pdfs" -eq 14 ]; then
    ok "14 filings in reports_nse/"
  else
    problem "reports_nse/ has $pdfs PDFs, need 14; the exact names are in research/corpus_manifest.json"
  fi

  if command -v python >/dev/null 2>&1; then
    if python -c 'import socket, sys; s = socket.socket(); s.settimeout(0.2); sys.exit(0 if s.connect_ex(("127.0.0.1", 8001)) == 0 else 1)'; then
      note "port 8001 is already in use; stop the other process unless it is this API"
    fi
  fi

  printf '\n'
  if [ "$PROBLEMS" -gt 0 ]; then
    printf '    %d problem(s). Fix the MISSING lines, then run ./reproduce.sh doctor again.\n' "$PROBLEMS"
    exit 1
  fi
  printf '    Environment ready. Next: ./reproduce.sh preflight\n'
}

step_preflight() {
  say "Preflight: tools, configuration, infrastructure"
  command -v python >/dev/null || die "python not found"
  command -v curl   >/dev/null || die "curl not found (used for the health check)"

  [ -f .env ] || die "backend-ai/.env is missing; copy .env.reproduction.example and fill it in"
  grep -q '^LLM_PROVIDER=openai'       .env || note "LLM_PROVIDER is not openai: results will not match the paper"
  grep -q '^EMBEDDING_PROVIDER=openai' .env || note "EMBEDDING_PROVIDER is not openai: results will not match the paper"
  grep -q '^OPENAI_API_KEY=..*'        .env || note "OPENAI_API_KEY looks empty"

  [ -d "$REPO_ROOT/reports_nse" ] || die "reports_nse/ is missing: the 14 annual reports are required"
  ls "$REPO_ROOT"/reports_nse/*.pdf >/dev/null 2>&1 || die "reports_nse/ contains no PDFs"

  if command -v docker >/dev/null; then
    say "Starting Postgres, Redis and Qdrant"
    if ! ( cd "$REPO_ROOT" && docker compose up -d --wait ); then
      note "compose --wait unavailable; starting without it and polling Postgres"
      ( cd "$REPO_ROOT" && docker compose up -d ) || \
        die "docker compose failed; check that Docker is running (AGENT_REPRODUCTION.md section 11)"
      wait_for_postgres
    fi
  else
    note "docker not found; start Postgres, Redis and Qdrant yourself"
  fi
}

wait_for_postgres() {
  local i
  for i in $(seq 1 60); do
    if docker compose -f "$REPO_ROOT/docker-compose.yml" \
         exec -T postgres pg_isready -U postgres -d equity_research >/dev/null 2>&1; then
      note "Postgres ready"
      return 0
    fi
    sleep 1
  done
  die "Postgres did not become ready within 60 s"
}

ensure_schema() {
  # The API creates these tables at startup; indexing without it fails on a
  # fresh volume with: relation "companies" does not exist.
  python -c "from src.db.database import init_db; init_db()" || \
    die "schema creation failed; is Postgres running and DATABASE_URL correct? See AGENT_REPRODUCTION.md section 11"
}

step_schema() {
  say "Step 0: database schema"
  note "Creates any missing tables from the SQLAlchemy models, exactly as the API does at startup."
  note "Idempotent: existing tables and rows are left alone. No model call, no spend."
  ensure_schema
  note "Schema ready."
}

manifest_matches() {
  [ -f "$REPO_ROOT/research/corpus_manifest.json" ] || return 1
  python - "$REPO_ROOT" <<'PY'
import hashlib
import json
import pathlib
import sys

root = pathlib.Path(sys.argv[1])
manifest = json.loads((root / "research" / "corpus_manifest.json").read_text())
for filing in manifest.get("filings", []):
    path = root / filing["path"]
    if not path.is_file():
        raise SystemExit(1)
    if hashlib.sha256(path.read_bytes()).hexdigest() != filing["sha256"]:
        raise SystemExit(1)
raise SystemExit(0)
PY
}

step_manifest() {
  say "Step 1: corpus manifest"
  note "Hashes the 14 filings and writes research/corpus_manifest.json."
  note "Expect 14 filings, 7 companies, 5,581 pages."
  if manifest_matches; then
    note "research/corpus_manifest.json already matches all 14 filings; skipping."
    note "Delete it to rebuild from the PDFs."
  else
    python scripts/build_corpus_manifest.py
  fi
}

step_index() {
  say "Step 2: index the corpus"
  note "Dry run first: lists what would be indexed, spends nothing."
  python scripts/index_corpus.py --dry-run

  note "Ensuring the database schema exists before writing to it."
  ensure_schema

  note "One filing end to end: HUL FY2025, about 236 pages and 560 chunks."
  note "--recreate drops and rebuilds the collection at the configured dimension."
  note "Cost: about \$0.008."
  python scripts/index_corpus.py --recreate --only HINDUNILVR:FY2025

  note "Before indexing the rest, ask one question and check that the answer cites a page."
  note "Start the API in another terminal with:  ./reproduce.sh api"
  note "If the answer has no page, stop here: the rest of the run would be wasted."
  if [ "${ASSUME_YES:-0}" = "1" ]; then
    note "ASSUME_YES=1: the manual page check is skipped. Run 'index' once"
    note "interactively if you have not seen a cited answer from this corpus."
  else
    pause "Press Enter when the check passed, or Ctrl-C to stop."
  fi

  note "Remaining 13 filings. Resumable: files already indexed are skipped."
  note "Recorded: 9,646 points, \$0.1575, about 21 minutes."
  confirm "Index the remaining filings (about \$0.16 of embeddings)?"
  python scripts/index_corpus.py
}

step_questions() {
  say "Step 3: build the questions"
  note "No model and no Qdrant: reads the Statement of Profit and Loss with word coordinates."
  note "Writes research/questions.json."
  note "Expect 58 main (21 derived), 10 period pairs, 10 controls, 7 abstention."
  if [ -f "$REPO_ROOT/research/questions.json" ] && [ "${REBUILD_QUESTIONS:-0}" != "1" ]; then
    note "research/questions.json is present; skipping. Use REBUILD_QUESTIONS=1 to rebuild."
  else
    python scripts/make_questions.py
  fi
}

start_api() {
  say "Starting the API on port 8001"
  python -m uvicorn src.main:app --port 8001 &
  API_PID=$!
  local i
  for i in $(seq 1 40); do
    if curl -sf http://localhost:8001/api/v1/status >/dev/null; then
      note "API ready (pid $API_PID)"
      return 0
    fi
    sleep 1
  done
  die "the API did not answer /api/v1/status within 40 s; check port 8001 and the uvicorn traceback (AGENT_REPRODUCTION.md section 11)"
}

step_api() {
  start_api
  note "API is running. Ctrl-C to stop."
  wait "$API_PID"
}

ensure_api() {
  if [ -z "$API_PID" ] || ! kill -0 "$API_PID" 2>/dev/null; then
    start_api
  fi
}

run_summary()  { printf '%s/outputs/runs/%s/summary.json' "$REPO_ROOT" "$(rid "$1")"; }
done_run()     { [ -f "$(run_summary "$1")" ]; }
partial_run()  { [ -f "$REPO_ROOT/outputs/runs/$(rid "$1")/turns.jsonl" ] && [ ! -f "$(run_summary "$1")" ]; }

run_experiment() {
  base="$1"
  shift
  if done_run "$base"; then
    note "$(rid "$base") already complete; skipping."
    return 0
  fi
  if partial_run "$base"; then
    die "$(rid "$base") has turns but no summary.json; remove outputs/runs/$(rid "$base") or use a new RUN_TAG"
  fi
  python scripts/experiment.py "$@"
}

step_runs() {
  say "Step 4: run the suites"
  note "Run tag: $RUN_TAG. Ids become <recorded id>-$RUN_TAG, e.g. $(rid m1-02)."
  note "Spend is recorded in $MINERVA_COST_LEDGER, not the bundled ledger."
  note "The harness stops if this reproduction crosses \$2.50."
  for base in m1-02 n1-02 m3-03 m3-04 m2-01 m2-02 m4-01 \
              abst-pipe-strict abst-single-weak; do
    if partial_run "$base"; then
      die "partial run $(rid "$base") has turns but no summary.json; remove outputs/runs/$(rid "$base") or use a new RUN_TAG"
    fi
  done
  note "Every run calls the HTTP API, so the API is started first."
  note "Recorded total for these suites: about \$0.92. The ledger is the authority."
  confirm "Run the paid suites (m1, n1, m2, m4 and two abstention runs)?"
  ensure_api

  say "$(rid m1-02): multi-agent accuracy, 58 main + 10 controls + 7 abstention"
  note "Recorded: 27/53 main (50.9%), numeric 71.7%, page 54.7%, \$0.424710"
  run_experiment m1-02 m1 --run-id "$(rid m1-02)"

  say "$(rid n1-02): single ReAct agent, same model, tools and prompt"
  note "Recorded: 10/52 (19.2%), numeric 73.1%, page 23.1%, \$0.382449"
  run_experiment n1-02 n1 --run-id "$(rid n1-02)"

  say "$(rid m3-03): dense retrieval, depth 50, no chat call"
  note "Recorded: hit@10 31.0%, MRR@10 0.1374, \$0"
  run_experiment m3-03 m3 --run-id "$(rid m3-03)"

  say "$(rid m3-04): same 50 candidates, BM25 rerank"
  note "Recorded: hit@10 58.6% (34/58), MRR@10 0.3219, \$0"
  run_experiment m3-04 m3 --run-id "$(rid m3-04)"

  say "$(rid m2-01): router stability, 30 questions with five rewrites each"
  note "Recorded: 150/150 to company analysis"
  run_experiment m2-01 m2 --run-id "$(rid m2-01)"

  say "$(rid m2-02): route selection on 18 labelled prompts"
  note "Recorded: 10/15 in scope, raw 9/18, \$0.003653"
  run_experiment m2-02 m2 --run-id "$(rid m2-02)" --probe

  say "$(rid m4-01): six injected faults"
  note "Recorded: 5 of 6 detected; the no-filing case returns an empty result"
  run_experiment m4-01 m4 --run-id "$(rid m4-01)"

  say "$(rid abst-pipe-strict): pipeline with the no-memory line"
  note "Recorded: 4 strict / 2 hedged / 1 answered, \$0.035032"
  note "--warmup 0 is required: the default warm-up spends on the main suite."
  run_experiment abst-pipe-strict m1 --run-id "$(rid abst-pipe-strict)" \
    --only-suite abstention --prompt-variant strict --warmup 0

  say "$(rid abst-single-weak): single agent without the line"
  note "Recorded: 3 strict / 1 hedged / 3 failed; after retry 4 / 1 / 2, \$0.028288"
  note "Failures are HTTP 500 at the recursion limit; ./reproduce.sh retry re-runs them."
  run_experiment abst-single-weak n1 --run-id "$(rid abst-single-weak)" \
    --only-suite abstention --prompt-variant weak --warmup 0
}

step_retry() {
  say "Step 4b: retry failed abstention turns (optional)"
  run="$(rid abst-single-weak)"
  [ -f "$REPO_ROOT/outputs/runs/$run/turns.jsonl" ] || die "no run $run; run ./reproduce.sh runs first"

  ids=$(python - "$run" "$REPO_ROOT/outputs/runs" <<'PY'
import json
import pathlib
import sys

path = pathlib.Path(sys.argv[2]) / sys.argv[1] / "turns.jsonl"
failed = []
for line in path.read_text().splitlines():
    if not line.strip():
        continue
    turn = json.loads(line)
    if turn.get("suite") == "abstention" and turn.get("error"):
        failed.append(turn["question_id"])
print(",".join(failed))
PY
)

  if [ -z "$ids" ]; then
    note "No failed turns; nothing to retry."
    return 0
  fi

  if [ -f "$REPO_ROOT/outputs/runs/$run-retry/summary.json" ]; then
    note "$run-retry already complete; skipping."
    return 0
  fi
  if [ -f "$REPO_ROOT/outputs/runs/$run-retry/turns.jsonl" ]; then
    die "partial retry run $run-retry has turns but no summary.json; remove outputs/runs/$run-retry or use a new RUN_TAG"
  fi

  note "Failed: $ids"
  note "The paper's single/weak cell is the original run plus this retry."
  note "Cost: about \$0.02."
  confirm "Re-run ${ids}?"
  ensure_api
  python scripts/experiment.py n1 --run-id "$run-retry" \
    --only-suite abstention --prompt-variant weak --warmup 0 --only-ids "$ids"
}

step_analyse() {
  say "Step 5: rebuild the tables"
  note "Reads outputs/runs/ and makes no model call."
  note "Run tag: $RUN_TAG. Missing runs are skipped, so a partial reproduction still works."
  python scripts/analyse.py \
    --runs "$(rid m3-03)" "$(rid m3-04)" \
           "$(rid m1-02)" "$(rid n1-02)" \
           "$(rid m2-01)" "$(rid m2-02)" "$(rid m4-01)" \
           "$(rid abst-pipe-strict)" "$(rid abst-single-weak)" \
           "$(rid abst-single-weak)-retry" \
    --out "$TABLES_OUT"

  note "Tables: $TABLES_OUT"
  note "The committed per-question CSVs stay in paper/evidence/; verify reads the run records directly."
}

step_verify() {
  say "Step 6: verify the reproduction against the paper"
  [ -f "$REPO_ROOT/outputs/runs/$(rid m1-02)/turns.jsonl" ] || \
    die "no run $(rid m1-02); run ./reproduce.sh runs first"

  step_analyse

  note "Comparing paper/tables/ with $TABLES_OUT."
  note "A few questions may flip: the model is stochastic. Direction should hold."
  python - "$RUN_TAG" "$REPO_ROOT" <<'PY'
import csv
import json
import sys
from pathlib import Path

tag, root = sys.argv[1], Path(sys.argv[2])
paper = root / "paper"
repro = root / "outputs" / "tables-repro"
runs = root / "outputs" / "runs"


def md_rows(path):
    if not path.exists():
        return []
    lines = [l.strip() for l in path.read_text().splitlines() if l.strip().startswith("|")]
    if not lines:
        return []

    def cells(line):
        return [c.strip() for c in line.strip("|").split("|")]

    header = cells(lines[0])
    rows = []
    for line in lines[1:]:
        values = cells(line)
        if all(set(v) <= set("-: ") for v in values):
            continue
        rows.append(dict(zip(header, values)))
    return rows


def find(rows, **want):
    for row in rows:
        if all(row.get(k) == v for k, v in want.items()):
            return row
    return None


def number(text):
    if text is None:
        return None
    text = str(text).strip().rstrip("%")
    try:
        return float(text)
    except ValueError:
        return None


def turns(run_id):
    path = runs / run_id / "turns.jsonl"
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def main_turns(run_id):
    return [
        t for t in turns(run_id)
        if t.get("suite") == "main" and not t.get("warmup") and t.get("error") is None
    ]


def csv_rows(path):
    if not path.exists():
        return []
    with path.open() as handle:
        return list(csv.DictReader(handle))


rows = []


def add(label, p, r, fmt=None):
    pv, rv = number(p), number(r)
    delta = fmt.format(rv - pv) if fmt and pv is not None and rv is not None else ""
    rows.append((label, "n/a" if p is None else str(p), "n/a" if r is None else str(r), delta))


def add_count(label, pc, pn, rc, rn):
    p = f"{pc}/{pn}" if pn else None
    r = f"{rc}/{rn}" if rn else None
    delta = f"{rc - pc:+d}" if pn and rn else ""
    rows.append((label, p or "n/a", r or "n/a", delta))


pm = csv_rows(paper / "evidence" / "m1-02_main.csv")
pn = csv_rows(paper / "evidence" / "n1-02_main.csv")
pa = csv_rows(paper / "evidence" / "ablation_pairs.csv")
rm = main_turns(f"m1-02-{tag}")
rn = main_turns(f"n1-02-{tag}")


def correct(records, key="correct"):
    return sum(1 for record in records if record.get(key) is True or record.get(key) == "True")


add_count("m1 main correct", correct(pm), len(pm), correct(rm), len(rm))
add_count("n1 main correct", correct(pn), len(pn), correct(rn), len(rn))

p_runs = md_rows(paper / "tables" / "runs_summary.md")
r_runs = md_rows(repro / "runs_summary.md")
p_m1 = find(p_runs, run="m1-02")
r_m1 = find(r_runs, run=f"m1-02-{tag}")
p_n1 = find(p_runs, run="n1-02")
r_n1 = find(r_runs, run=f"n1-02-{tag}")

for prefix, prow, rrow in (("m1", p_m1, r_m1), ("n1", p_n1, r_n1)):
    for column, label in (("main numeric", "numeric"), ("main page", "page")):
        add(f"{prefix} {label}", prow.get(column) if prow else None,
            rrow.get(column) if rrow else None, "{:+.1f}pp")

p_multi = sum(r["multi_correct"] == "True" for r in pa)
p_single = sum(r["single_correct"] == "True" for r in pa)
p_multi_only = sum(
    r["multi_correct"] == "True" and r["single_correct"] != "True" for r in pa
)
p_single_only = sum(
    r["single_correct"] == "True" and r["multi_correct"] != "True" for r in pa
)
multi = {t["question_id"]: t for t in rm}
single = {t["question_id"]: t for t in rn}
common = sorted(set(multi) & set(single))
r_multi = sum(bool(multi[q].get("correct")) for q in common)
r_single = sum(bool(single[q].get("correct")) for q in common)
r_multi_only = sum(bool(multi[q].get("correct")) and not single[q].get("correct") for q in common)
r_single_only = sum(bool(single[q].get("correct")) and not multi[q].get("correct") for q in common)

add_count("paired n", len(pa), len(pa), len(common), len(common))
add_count("paired multi correct", p_multi, len(pa), r_multi, len(common))
add_count("paired single correct", p_single, len(pa), r_single, len(common))
add_count("paired multi-only", p_multi_only, len(pa), r_multi_only, len(common))
add_count("paired single-only", p_single_only, len(pa), r_single_only, len(common))

p_m3 = md_rows(paper / "tables" / "m3_retrieval.md")
r_m3 = md_rows(repro / "m3_retrieval.md")
for run, name in (("m3-03", "dense"), ("m3-04", "reranked")):
    prow = find(p_m3, run=run)
    rrow = find(r_m3, run=f"{run}-{tag}")
    add(f"{name} hit@10", prow.get("hit@10") if prow else None,
        rrow.get("hit@10") if rrow else None, "{:+.1f}pp")
    add(f"{name} MRR@10", prow.get("MRR@10") if prow else None,
        rrow.get("MRR@10") if rrow else None, "{:+.4f}")

p_route = md_rows(paper / "tables" / "m2-01_routing.md")
r_route = md_rows(repro / f"m2-01-{tag}_routing.md")


def min_agreement(records):
    values = [number(r.get("agreement")) for r in records]
    values = [v for v in values if v is not None]
    return f"{min(values):.1f}%" if values else None


add("m2-01 min agreement", min_agreement(p_route), min_agreement(r_route), "{:+.1f}pp")

def find_value(records, column, value):
    for record in records:
        if record.get(column) == value:
            return record
    return None


p_probe = md_rows(paper / "tables" / "m2-02_probe_by_route.md")
r_probe = md_rows(repro / f"m2-02-{tag}_probe_by_route.md")
p_all = find_value(p_probe, "expected route", "all")
r_all = find_value(r_probe, "expected route", "all")
add_count(
    "m2-02 raw agreement",
    int(p_all["correct"]) if p_all else 0, int(p_all["n"]) if p_all else 0,
    int(r_all["correct"]) if r_all else 0, int(r_all["n"]) if r_all else 0,
)

p_faults = [r for r in md_rows(paper / "tables" / "m4_faults.md") if r.get("run") == "m4-01"]
r_faults = [
    r for r in md_rows(repro / "m4_faults.md") if r.get("run") == f"m4-01-{tag}"
]
add_count(
    "m4 faults detected",
    sum(1 for r in p_faults if r.get("detected") == "yes"), len(p_faults),
    sum(1 for r in r_faults if r.get("detected") == "yes"), len(r_faults),
)

p_abst = md_rows(paper / "tables" / "abstention_2x2.md")
r_abst = md_rows(repro / "abstention_2x2.md")
for architecture, prompt in (
    ("pipeline", "weak"), ("pipeline", "strict"),
    ("single", "weak"), ("single", "strict"),
):
    prow = find(p_abst, architecture=architecture, prompt=prompt)
    rrow = find(r_abst, architecture=architecture, prompt=prompt)
    add_count(
        f"abst {architecture}/{prompt} strict",
        int(prow["strict abstention"]) if prow else 0, int(prow["n"]) if prow else 0,
        int(rrow["strict abstention"]) if rrow else 0, int(rrow["n"]) if rrow else 0,
    )

width = max(len(row[0]) for row in rows) + 2
print()
print(f"{'metric':<{width}}{'paper':>20}{'repro':>20}{'delta':>10}")
print("-" * (width + 50))
for label, p, r, delta in rows:
    print(f"{label:<{width}}{p:>20}{r:>20}{delta:>10}")
print()
missing = [label for label, p, r, delta in rows if r == "n/a"]
if missing:
    print("INCOMPLETE: the reproduction has no value for: " + ", ".join(missing))
    print("Run the missing suite(s), then run verify again.")
    raise SystemExit(2)
print("All rows present. Deltas are expected: the model is not deterministic.")
print("Check the direction, not row equality. A collapse (m1 near 10/53, or")
print("the page gap gone) is a failure; a few flipped questions are not.")
PY
}

step_regrade() {
  say "Step 7: re-grade a stored run (optional, no spend)"
  note "Use after changing the grading rules. Writes a <run>-regraded directory."
  note "Run tag: $RUN_TAG."
  python scripts/regrade_run.py "$(rid m1-02)"
}

step_ledger() {
  say "Step 8: ledger"
  note "Reproduction ledger: $MINERVA_COST_LEDGER"
  note "The bundled ledger (492 entries, \$1.751407) is left untouched."
  note "The ledger, not the process, is the authority on spend."
  python - <<'PY'
from src.services import cost_ledger

t = cost_ledger.total()
print(f"entries: {t['entries']}")
print(f"total:   ${t['usd']:.6f}")
for kind, usd in sorted(t["by_kind"].items()):
    print(f"  {kind:12} ${usd:.6f}")
PY
}

# ---------------------------------------------------------------- dispatch

usage() {
  cat <<'EOF'
Usage: ./reproduce.sh [step]

Steps:
  doctor      check the toolchain and print install hints (no changes)
  preflight   check tools and .env, start the docker services
  schema      create missing database tables (idempotent)
  manifest    hash the 14 filings
  index       index the corpus (paid embeddings)
  questions   build research/questions.json
  api         start the API on 8001 and wait
  runs        run every suite (paid chat), tagged by RUN_TAG
  retry       re-run failed abstention turns (optional, paid)
  analyse     rebuild the tables for the tagged runs
  verify      compare the reproduction with the paper
  regrade     re-grade a stored run (no spend)
  ledger      print the spend summary
  all         doctor, preflight, schema, manifest, index, questions, runs, retry,
              verify, ledger

Full reproduction costs about $1.10. Each paid block asks first.
Set RUN_TAG=name to separate repeated reproductions (default: repro).
Set ASSUME_YES=1 for unattended use after the owner approves the spend.
Set REBUILD_QUESTIONS=1 to regenerate research/questions.json.
Set MINERVA_COST_LEDGER=/path.jsonl to choose the spend file.

If a step fails, read the message and see section 11 of
AGENT_REPRODUCTION.md; then re-run only the failed step.
EOF
}

case "${1:-all}" in
  -h|--help|help) usage ;;
  doctor)    step_doctor ;;
  preflight) step_preflight ;;
  schema)    step_schema ;;
  manifest)  step_manifest ;;
  index)     step_index ;;
  questions) step_questions ;;
  api)       step_api ;;
  runs)      step_runs ;;
  retry)     step_retry ;;
  analyse)   step_analyse ;;
  verify)    step_verify ;;
  regrade)   step_regrade ;;
  ledger)    step_ledger ;;
  all)
    step_doctor
    step_preflight
    step_schema
    step_manifest
    step_index
    step_questions
    step_runs
    step_retry
    step_verify
    step_ledger
    ;;
  *) usage; exit 1 ;;
esac
