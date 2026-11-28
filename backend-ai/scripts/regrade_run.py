"""Re-grade a stored run with the current grader, without new model calls.

The answers are immutable; only the measurement changes. This writes a new run
directory and records ``regraded_from`` in its manifest, so the original run
stays intact and the paper can quote the corrected grading.

    python scripts/regrade_run.py calibration-03
    python scripts/regrade_run.py m1-01 --new-run-id m1-01-regraded
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from experiment import grade_answer  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
RUNS = ROOT / "outputs" / "runs"
QUESTIONS = ROOT / "research" / "questions.json"


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("run_id")
    parser.add_argument("--new-run-id", default=None)
    parser.add_argument("--questions", type=Path, default=QUESTIONS)
    args = parser.parse_args()

    source = RUNS / args.run_id
    if not source.exists():
        raise SystemExit(f"no such run: {source}")
    target = RUNS / (args.new_run_id or f"{args.run_id}-regraded")
    if target.exists() and any(target.iterdir()):
        raise SystemExit(f"refusing to overwrite non-empty {target}")
    target.mkdir(parents=True, exist_ok=True)

    data = json.loads(args.questions.read_text())
    by_id = {
        question["question_id"]: question
        for suite in ("main", "controls", "abstention")
        for question in data.get(suite, [])
    }

    turns = []
    with (source / "turns.jsonl").open() as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            turn = json.loads(line)
            answer = turn.get("answer") or ""
            if answer and turn.get("question_id") in by_id:
                turn.update(grade_answer(by_id[turn["question_id"]], answer))
            turn["regraded_from"] = args.run_id
            turns.append(turn)

    with (target / "turns.jsonl").open("w") as handle:
        for turn in turns:
            handle.write(json.dumps(turn) + "\n")

    manifest = json.loads((source / "manifest.json").read_text())
    manifest["regraded_from"] = args.run_id
    manifest["regraded_at"] = _utc_now()
    manifest["note"] = "answers unchanged; grading recomputed with the current grader"
    (target / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")

    measured = [turn for turn in turns if turn.get("error") is None]
    main = [turn for turn in measured if turn.get("suite") == "main"]
    summary = {
        "run_id": target.name,
        "suite": manifest.get("suite"),
        "regraded_from": args.run_id,
        "turns": len(turns),
        "measured": len(measured),
        "correct": sum(1 for turn in measured if turn.get("correct")),
        "main_n": len(main),
        "main_correct": sum(1 for turn in main if turn.get("correct")),
        "finished_at": _utc_now(),
    }
    (target / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
