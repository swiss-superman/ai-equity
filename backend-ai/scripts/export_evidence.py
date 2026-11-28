"""Export the per-question evidence behind the paper's accuracy tables.

The run records are JSONL and contain full answers. This script writes a
compact CSV per run plus the paired ablation table, so a reader can audit the
grade without loading the harness.

    python scripts/export_evidence.py
    python scripts/export_evidence.py --out paper/evidence
"""

from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RUNS = ROOT / "outputs" / "runs"
DEFAULT_OUT = ROOT / "paper" / "evidence"

FIELDS = [
    "question_id",
    "ticker",
    "metric",
    "year",
    "gold_value",
    "gold_unit",
    "numeric_match",
    "page_match",
    "correct",
    "abstained",
    "latency_ms",
    "cost_usd",
    "gold_pages",
    "cited_pages",
    "answer",
]


def _load(run_id: str) -> list[dict]:
    path = RUNS / run_id / "turns.jsonl"
    with path.open() as handle:
        return [json.loads(line) for line in handle if line.strip()]


def _cited_pages(turn: dict) -> str:
    pages = []
    for source in turn.get("sources") or []:
        start = source.get("page_number")
        end = source.get("page_end") or start
        if start is None:
            continue
        pages.append(f"{start}-{end}" if end != start else str(start))
    return ";".join(dict.fromkeys(pages))


def _row(turn: dict) -> dict:
    return {
        "question_id": turn.get("question_id"),
        "ticker": turn.get("ticker"),
        "metric": turn.get("metric"),
        "year": turn.get("year"),
        "gold_value": turn.get("gold_value"),
        "gold_unit": turn.get("gold_unit"),
        "numeric_match": turn.get("numeric_match"),
        "page_match": turn.get("page_match"),
        "correct": turn.get("correct"),
        "abstained": turn.get("abstained"),
        "latency_ms": turn.get("latency_ms"),
        "cost_usd": turn.get("cost_usd"),
        "gold_pages": ",".join(str(page) for page in turn.get("gold_pages") or []),
        "cited_pages": _cited_pages(turn),
        "answer": (turn.get("answer") or "").replace("\r", " ").replace("\n", " "),
    }


def _write(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)
    print(f"{path} ({len(rows)} rows)")


def _abstention_rows(
    run_ids: list[str], architecture: str, prompt: str
) -> list[dict]:
    """One row per question in a cell, with retries replacing failures.

    A run that re-ran only the failed turns is merged into the cell it belongs
    to: a successful retry replaces the failed row, and a question is never
    counted twice. The ``run`` column keeps the run that produced the row.
    """
    by_question: dict[str, dict] = {}
    for run_id in run_ids:
        if not (RUNS / run_id / "turns.jsonl").exists():
            # An optional retry run may not exist yet; the exporter still
            # works on the runs that do.
            continue
        for turn in _load(run_id):
            if turn.get("suite") != "abstention":
                continue
            error = turn.get("error") or ""
            question_id = turn.get("question_id")
            existing = by_question.get(question_id)
            if existing is None or (existing["error"] and not error):
                by_question[question_id] = {
                    "run": run_id,
                    "architecture": architecture,
                    "prompt": prompt,
                    "question_id": question_id,
                    "company": turn.get("company"),
                    "year": turn.get("year"),
                    "abstained": turn.get("abstained"),
                    "correct": turn.get("correct"),
                    "error": error.splitlines()[0] if error else "",
                    "cost_usd": turn.get("cost_usd"),
                    "answer": (turn.get("answer") or "").replace("\r", " ").replace("\n", " "),
                }
    return list(by_question.values())


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args()

    multi = [
        turn for turn in _load("m1-02")
        if turn.get("suite") == "main" and not turn.get("error")
    ]
    single = [
        turn for turn in _load("n1-02")
        if turn.get("suite") == "main" and not turn.get("error")
    ]
    _write(args.out / "m1-02_main.csv", [_row(turn) for turn in multi])
    _write(args.out / "n1-02_main.csv", [_row(turn) for turn in single])

    by_single = {turn["question_id"]: turn for turn in single}
    pairs = []
    for turn in multi:
        other = by_single.get(turn["question_id"])
        if other is None:
            continue
        pairs.append({
            "question_id": turn["question_id"],
            "ticker": turn.get("ticker"),
            "metric": turn.get("metric"),
            "year": turn.get("year"),
            "multi_correct": bool(turn.get("correct")),
            "single_correct": bool(other.get("correct")),
            "multi_numeric": bool(turn.get("numeric_match")),
            "single_numeric": bool(other.get("numeric_match")),
            "multi_page": bool(turn.get("page_match")),
            "single_page": bool(other.get("page_match")),
        })
    pairs_path = args.out / "ablation_pairs.csv"
    pairs_path.parent.mkdir(parents=True, exist_ok=True)
    with pairs_path.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(pairs[0]))
        writer.writeheader()
        writer.writerows(pairs)
    print(f"{pairs_path} ({len(pairs)} rows)")

    abstention = (
        _abstention_rows(["m1-02"], "pipeline", "weak")
        + _abstention_rows(["abst-pipe-strict"], "pipeline", "strict")
        + _abstention_rows(["n1-02"], "single", "strict")
        + _abstention_rows(
            ["abst-single-weak-regraded", "abst-single-weak-retry-regraded"],
            "single",
            "weak",
        )
    )
    abstention_path = args.out / "abstention_2x2.csv"
    with abstention_path.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(abstention[0]))
        writer.writeheader()
        writer.writerows(abstention)
    print(f"{abstention_path} ({len(abstention)} rows)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
