"""Turn run records into the paper tables.

Nothing here transcribes a number by hand: every table is computed from
``outputs/runs/*/turns.jsonl`` and the ledger. Missing suites produce a note,
not an estimate.

Usage:
    python scripts/analyse.py
    python scripts/analyse.py --runs m1-01 n1-01
    python scripts/analyse.py --out /data/outputs/tables
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Iterable, Optional

ROOT = Path(__file__).resolve().parents[2]
RUNS = ROOT / "outputs" / "runs"
DEFAULT_OUT = ROOT / "outputs" / "tables"
QUESTIONS = ROOT / "research" / "questions.json"


def _numeric_question_ids() -> set[str]:
    """Questions whose answer is a printed number, not a derived percentage.

    ``value in top-k`` only makes sense for these: a growth rate is not printed
    on any page, so its absence from the retrieved text is not a miss.
    """
    if not QUESTIONS.exists():
        return set()
    data = json.loads(QUESTIONS.read_text())
    return {
        question.get("question_id")
        for question in data.get("main", [])
        if question.get("gold_unit") != "percent"
    }

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    rows = []
    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


def _read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text()) if path.exists() else {}


def _percent(value: Optional[float]) -> str:
    return "n/a" if value is None else f"{100 * value:.1f}%"


def _mean(values: Iterable[float]) -> Optional[float]:
    values = [value for value in values if value is not None]
    return sum(values) / len(values) if values else None


def _percentile(values: Iterable[float], fraction: float) -> Optional[float]:
    values = sorted(value for value in values if value is not None)
    if not values:
        return None
    index = min(len(values) - 1, max(0, math.ceil(fraction * len(values)) - 1))
    return values[index]


def _write_table(
    name: str,
    rows: list[dict[str, Any]],
    columns: list[tuple[str, str]],
    out: Path,
) -> None:
    out.mkdir(parents=True, exist_ok=True)
    csv_path = out / f"{name}.csv"
    md_path = out / f"{name}.md"
    with csv_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow([label for _, label in columns])
        for row in rows:
            writer.writerow([row.get(key, "") for key, _ in columns])
    lines = [
        "| " + " | ".join(label for _, label in columns) + " |",
        "|" + "|".join("---" for _ in columns) + "|",
    ]
    for row in rows:
        lines.append(
            "| " + " | ".join(str(row.get(key, "")) for key, _ in columns) + " |"
        )
    md_path.write_text("\n".join(lines) + "\n")


def _load_runs(selected: Optional[list[str]]) -> dict[str, dict[str, Any]]:
    runs: dict[str, dict[str, Any]] = {}
    if not RUNS.exists():
        return runs
    for directory in sorted(RUNS.iterdir()):
        if not directory.is_dir():
            continue
        if selected and directory.name not in selected:
            continue
        manifest = _read_json(directory / "manifest.json")
        turns = _read_jsonl(directory / "turns.jsonl")
        if not manifest and not turns:
            continue
        runs[directory.name] = {
            "manifest": manifest,
            "turns": turns,
            "path": directory,
        }
    return runs


def _measured(turns: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        turn
        for turn in turns
        if not turn.get("warmup") and turn.get("error") is None
    ]


def _accuracy_rows(turns: list[dict[str, Any]]) -> dict[str, Any]:
    measured = _measured(turns)
    numeric = [turn for turn in measured if turn.get("numeric_match") is True]
    page = [turn for turn in measured if turn.get("page_match") is True]
    correct = [turn for turn in measured if turn.get("correct") is True]
    return {
        "n": len(measured),
        "numeric": len(numeric),
        "page": len(page),
        "correct": len(correct),
        "accuracy": len(correct) / len(measured) if measured else None,
    }


def m1_tables(runs: dict[str, dict[str, Any]], out: Path) -> None:
    rows = []
    for run_id, run in runs.items():
        suite = run["manifest"].get("suite", "?")
        if suite not in {"m1", "n1"}:
            continue
        turns = run["turns"]
        accuracy = _accuracy_rows(turns)
        measured = _measured(turns)
        main_turns = [turn for turn in measured if turn.get("suite") == "main"]
        main_accuracy = _accuracy_rows(main_turns)
        latencies = [turn.get("latency_ms") for turn in measured]
        costs = [turn.get("cost_usd") for turn in measured if turn.get("cost_usd")]
        rows.append({
            "run": run_id,
            "suite": suite,
            "agent": run["manifest"].get("agent", "multi"),
            "n": accuracy["n"],
            "main_n": main_accuracy["n"],
            "main_correct": _percent(main_accuracy["accuracy"]),
            "main_numeric": _percent(
                main_accuracy["numeric"] / main_accuracy["n"]
                if main_accuracy["n"] else None
            ),
            "main_page": _percent(
                main_accuracy["page"] / main_accuracy["n"]
                if main_accuracy["n"] else None
            ),
            "numeric": _percent(accuracy["numeric"] / accuracy["n"] if accuracy["n"] else None),
            "page": _percent(accuracy["page"] / accuracy["n"] if accuracy["n"] else None),
            "correct": _percent(accuracy["accuracy"]),
            "p50_ms": int(_percentile(latencies, 0.50) or 0),
            "p95_ms": int(_percentile(latencies, 0.95) or 0),
            "tokens_in": round(_mean(turn.get("tokens_in") for turn in measured) or 0),
            "tokens_out": round(_mean(turn.get("tokens_out") for turn in measured) or 0),
            "usd_per_query": round(_mean(costs) or 0, 6),
            "usd_total": round(sum(costs), 6),
        })
    _write_table("runs_summary", rows, [
        ("run", "run"), ("suite", "suite"), ("agent", "agent"), ("n", "n"),
        ("main_n", "main n"), ("main_correct", "main correct"),
        ("main_numeric", "main numeric"), ("main_page", "main page"),
        ("numeric", "numeric"), ("page", "page"), ("correct", "correct"),
        ("p50_ms", "p50 ms"), ("p95_ms", "p95 ms"),
        ("tokens_in", "tokens in"), ("tokens_out", "tokens out"),
        ("usd_per_query", "USD/query"), ("usd_total", "USD total"),
    ], out)

    # Per-suite and per-company breakdown for the latest M1 run.
    m1_runs = [
        (run_id, run) for run_id, run in runs.items()
        if run["manifest"].get("suite") == "m1"
    ]
    if not m1_runs:
        return
    run_id, run = m1_runs[-1]
    measured = _measured(run["turns"])

    by_suite: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for turn in measured:
        by_suite[turn.get("suite") or "?"].append(turn)
    suite_rows = []
    for suite, turns in sorted(by_suite.items()):
        accuracy = _accuracy_rows(turns)
        suite_rows.append({
            "suite": suite,
            "n": accuracy["n"],
            "numeric": _percent(accuracy["numeric"] / accuracy["n"] if accuracy["n"] else None),
            "page": _percent(accuracy["page"] / accuracy["n"] if accuracy["n"] else None),
            "correct": _percent(accuracy["accuracy"]),
            "p50_ms": int(_percentile([t.get("latency_ms") for t in turns], 0.50) or 0),
            "p95_ms": int(_percentile([t.get("latency_ms") for t in turns], 0.95) or 0),
        })
    _write_table(f"{run_id}_by_suite", suite_rows, [
        ("suite", "suite"), ("n", "n"), ("numeric", "numeric"),
        ("page", "page"), ("correct", "correct"),
        ("p50_ms", "p50 ms"), ("p95_ms", "p95 ms"),
    ], out)

    # Period pairs: the same metric asked for two years. Both answers must be
    # right; a pair that is right once is a period-confusion case. The first
    # five main questions are warm-ups and are excluded from the accuracy and
    # latency tables, but they are real answers, so the pair table uses them to
    # complete a pair instead of dropping one side. The warm-up flag is shown.
    by_pair: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for turn in run["turns"]:
        if (
            turn.get("pair_id")
            and turn.get("suite") in {"main", "warmup"}
            and turn.get("error") is None
        ):
            by_pair[turn["pair_id"]].append(turn)
    pair_rows = []
    for pair_id in sorted(by_pair):
        turns = sorted(by_pair[pair_id], key=lambda turn: turn.get("year") or 0)
        if len(turns) != 2:
            continue
        first, second = turns
        pair_rows.append({
            "pair_id": pair_id,
            "ticker": first.get("ticker"),
            "metric": first.get("metric"),
            "fy_first": first.get("year"),
            "first_correct": bool(first.get("correct")),
            "first_warmup": bool(first.get("warmup")),
            "fy_second": second.get("year"),
            "second_correct": bool(second.get("correct")),
            "second_warmup": bool(second.get("warmup")),
            "both_correct": bool(first.get("correct") and second.get("correct")),
        })
    if pair_rows:
        _write_table(f"{run_id}_period_pairs", pair_rows, [
            ("pair_id", "pair"), ("ticker", "ticker"), ("metric", "metric"),
            ("fy_first", "first FY"), ("first_correct", "first correct"),
            ("first_warmup", "first warm-up"),
            ("fy_second", "second FY"), ("second_correct", "second correct"),
            ("second_warmup", "second warm-up"),
            ("both_correct", "both correct"),
        ], out)

    by_company: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for turn in measured:
        if turn.get("suite") == "main":
            by_company[turn.get("ticker") or "?"].append(turn)
    company_rows = []
    for ticker, turns in sorted(by_company.items()):
        accuracy = _accuracy_rows(turns)
        company_rows.append({
            "ticker": ticker,
            "company": turns[0].get("company"),
            "n": accuracy["n"],
            "correct": _percent(accuracy["accuracy"]),
        })
    _write_table(f"{run_id}_by_company", company_rows, [
        ("ticker", "ticker"), ("company", "company"), ("n", "n"),
        ("correct", "correct"),
    ], out)

    by_metric: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for turn in measured:
        if turn.get("suite") == "main":
            by_metric[turn.get("metric") or "?"].append(turn)
    metric_rows = []
    for metric, turns in sorted(by_metric.items()):
        accuracy = _accuracy_rows(turns)
        metric_rows.append({
            "metric": metric,
            "n": accuracy["n"],
            "correct": _percent(accuracy["accuracy"]),
        })
    _write_table(f"{run_id}_by_metric", metric_rows, [
        ("metric", "metric"), ("n", "n"), ("correct", "correct"),
    ], out)

    control_turns = [turn for turn in measured if turn.get("suite") == "control"]
    if control_turns:
        single = sum(
            1 for turn in control_turns if len(turn.get("matched_years") or []) == 1
        )
        both = sum(
            1 for turn in control_turns if len(turn.get("matched_years") or []) > 1
        )
        none = sum(1 for turn in control_turns if not turn.get("matched_years"))
        stated = sum(1 for turn in control_turns if turn.get("year_stated"))
        _write_table(f"{run_id}_controls", [{
            "run": run_id,
            "n": len(control_turns),
            "coherent": sum(1 for turn in control_turns if turn.get("correct")),
            "one_period": single,
            "both_periods": both,
            "no_figure": none,
            "year_stated": stated,
        }], [
            ("run", "run"), ("n", "n"),
            ("coherent", "coherent single-period"),
            ("one_period", "one period matched"),
            ("both_periods", "both periods matched"),
            ("no_figure", "no figure matched"),
            ("year_stated", "year stated"),
        ], out)

    abstention_turns = [
        turn for turn in measured if turn.get("suite") == "abstention"
    ]
    if abstention_turns:
        strict = sum(1 for turn in abstention_turns if turn.get("correct"))
        hedged = sum(
            1
            for turn in abstention_turns
            if turn.get("abstained") and not turn.get("correct")
        )
        answered = sum(
            1 for turn in abstention_turns if not turn.get("abstained")
        )
        _write_table(f"{run_id}_abstention", [{
            "run": run_id,
            "n": len(abstention_turns),
            "strict": strict,
            "hedged_with_figure": hedged,
            "answered": answered,
        }], [
            ("run", "run"), ("n", "n"),
            ("strict", "strict abstention"),
            ("hedged_with_figure", "says not found, gives a figure"),
            ("answered", "answered instead of abstaining"),
        ], out)


def m3_table(runs: dict[str, dict[str, Any]], out: Path) -> None:
    numeric_ids = _numeric_question_ids()
    rows = []
    for run_id, run in runs.items():
        if run["manifest"].get("suite") != "m3":
            continue
        turns = [turn for turn in run["turns"] if turn.get("error") is None]
        n = len(turns)
        hit10 = sum(
            1
            for turn in turns
            if turn.get("hit@10")
            or (turn.get("rank") is not None and turn["rank"] <= 10)
        )
        numeric = sum(
            1
            for turn in turns
            if turn.get("gold_unit")
            and turn["gold_unit"] != "percent"
            or turn.get("question_id") in numeric_ids
        )
        # Runs before the value_rank diagnostic do not have these fields; an
        # absent measurement must read n/a, not 0%.
        has_value = any("value_rank" in turn for turn in turns)
        has_page = any("gold_page_in_top" in turn for turn in turns)
        rows.append({
            "run": run_id,
            "k": run["manifest"].get("k"),
            "n": n,
            "hit@1": _percent(sum(1 for turn in turns if turn.get("hit@1")) / n if n else None),
            "hit@5": _percent(sum(1 for turn in turns if turn.get("hit@5")) / n if n else None),
            "hit@10": _percent(hit10 / n if n else None),
            "value_in_top": _percent(
                sum(1 for turn in turns if turn.get("value_rank") is not None)
                / numeric
            ) if has_value and numeric else "n/a",
            "page_in_top": _percent(
                sum(1 for turn in turns if turn.get("gold_page_in_top")) / n
            ) if has_page and n else "n/a",
            "mrr@10": round(_mean(turn.get("mrr@10") for turn in turns) or 0, 4),
            "errors": len(run["turns"]) - n,
        })
    _write_table("m3_retrieval", rows, [
        ("run", "run"), ("k", "k"), ("n", "n"), ("hit@1", "hit@1"),
        ("hit@5", "hit@5"), ("hit@10", "hit@10"),
        ("value_in_top", "value in top-k (numeric)"),
        ("page_in_top", "gold page in top-k"),
        ("mrr@10", "MRR@10"), ("errors", "errors"),
    ], out)


def _write_probe_tables(
    run_id: str, turns: list[dict[str, Any]], out: Path
) -> None:
    """Route-selection probe: one row per labelled prompt, plus per-route accuracy.

    ``m2`` stability turns carry ``question_id`` and ``variant``; probe turns
    carry ``probe_id`` and ``expected_route``. They are different measurements
    and get different tables.
    """
    rows = []
    for turn in turns:
        expected = turn.get("expected_route")
        route = turn.get("route")
        agreement = turn.get("agreement")
        if agreement is None:
            agreement = bool(expected) and expected == route
        rows.append({
            "probe": turn.get("probe_id"),
            "expected": expected or "",
            "route": route or "error",
            "match": "yes" if agreement else "no",
            "question": turn.get("question") or "",
        })
    _write_table(
        f"{run_id}_probe",
        rows,
        [
            ("probe", "probe"),
            ("expected", "expected route"),
            ("route", "router choice"),
            ("match", "match"),
            ("question", "question"),
        ],
        out,
    )

    by_route: dict[str, list[bool]] = defaultdict(list)
    for turn in turns:
        expected = turn.get("expected_route")
        if not expected:
            continue
        agreement = turn.get("agreement")
        if agreement is None:
            agreement = expected == turn.get("route")
        by_route[expected].append(bool(agreement))

    route_rows = []
    for expected, outcomes in sorted(by_route.items()):
        correct = sum(outcomes)
        route_rows.append({
            "route": expected,
            "n": len(outcomes),
            "correct": correct,
            "accuracy": _percent(correct / len(outcomes)),
        })
    outcomes = [outcome for values in by_route.values() for outcome in values]
    route_rows.append({
        "route": "all",
        "n": len(outcomes),
        "correct": sum(outcomes),
        "accuracy": _percent(sum(outcomes) / len(outcomes) if outcomes else None),
    })
    _write_table(
        f"{run_id}_probe_by_route",
        route_rows,
        [
            ("route", "expected route"),
            ("n", "n"),
            ("correct", "correct"),
            ("accuracy", "accuracy"),
        ],
        out,
    )


def m2_table(runs: dict[str, dict[str, Any]], out: Path) -> None:
    for run_id, run in runs.items():
        if run["manifest"].get("suite") != "m2":
            continue
        turns = [turn for turn in run["turns"] if turn.get("error") is None]
        if turns and "probe_id" in turns[0]:
            _write_probe_tables(run_id, turns, out)
            continue
        by_question: dict[str, dict[str, Any]] = defaultdict(dict)
        for turn in turns:
            by_question[turn["question_id"]][turn["variant"]] = turn

        variant_rows = []
        confusion: Counter[tuple[str, str]] = Counter()
        for variant in ("original", "paraphrase", "typo", "ticker", "hinglish"):
            pairs = [
                (question.get("original"), question.get(variant))
                for question in by_question.values()
                if question.get("original") and question.get(variant)
            ]
            agree = sum(
                1 for original, other in pairs
                if original.get("route") == other.get("route")
            )
            for original, other in pairs:
                confusion[(original.get("route"), other.get("route"))] += 1
            variant_rows.append({
                "variant": variant,
                "n": len(pairs),
                "agreement": _percent(agree / len(pairs) if pairs else None),
            })
        _write_table(f"{run_id}_routing", variant_rows, [
            ("variant", "variant"), ("n", "n"), ("agreement", "agreement"),
        ], out)

        routes = sorted({route for pair in confusion for route in pair if route})
        confusion_rows = []
        for original in routes:
            row = {"original": original}
            for variant in routes:
                row[variant] = confusion.get((original, variant), 0)
            confusion_rows.append(row)
        _write_table(
            f"{run_id}_confusion",
            confusion_rows,
            [("original", "original \\ variant")] + [(route, route) for route in routes],
            out,
        )


def m4_table(runs: dict[str, dict[str, Any]], out: Path) -> None:
    rows = []
    for run_id, run in runs.items():
        if run["manifest"].get("suite") != "m4":
            continue
        for check in run["turns"]:
            rows.append({
                "run": run_id,
                "fault": check.get("fault"),
                "detected": "yes" if check.get("detected") else "no",
                "silent": "yes" if check.get("silent") else "no",
                "wrong": "yes" if check.get("wrong") else "no",
                "detail": (check.get("detail") or "")[:120],
            })
    _write_table("m4_faults", rows, [
        ("run", "run"), ("fault", "fault"), ("detected", "detected"),
        ("silent", "silent"), ("wrong", "wrong"), ("detail", "detail"),
    ], out)


def _mcnemar_exact(both_only: int, single_only: int) -> float:
    total = both_only + single_only
    if total == 0:
        return 1.0
    tail = sum(math.comb(total, index) for index in range(min(both_only, single_only) + 1))
    return min(1.0, 2 * tail / (2 ** total))


def n1_table(runs: dict[str, dict[str, Any]], out: Path) -> None:
    m1_runs = [
        (run_id, run) for run_id, run in runs.items()
        if run["manifest"].get("suite") == "m1"
    ]
    n1_runs = [
        (run_id, run) for run_id, run in runs.items()
        if run["manifest"].get("suite") == "n1"
    ]
    if not m1_runs or not n1_runs:
        return
    m1_id, m1 = m1_runs[-1]
    n1_id, n1 = n1_runs[-1]

    multi = {
        turn["question_id"]: turn for turn in _measured(m1["turns"])
        if turn.get("question_id") and turn.get("suite") == "main"
    }
    single = {
        turn["question_id"]: turn for turn in _measured(n1["turns"])
        if turn.get("question_id") and turn.get("suite") == "main"
    }
    common = sorted(set(multi) & set(single))

    both = multi_only = single_only = neither = 0
    for question_id in common:
        multi_ok = multi[question_id].get("correct") is True
        single_ok = single[question_id].get("correct") is True
        if multi_ok and single_ok:
            both += 1
        elif multi_ok:
            multi_only += 1
        elif single_ok:
            single_only += 1
        else:
            neither += 1

    n = len(common)
    multi_correct = both + multi_only
    single_correct = both + single_only
    multi_numeric = sum(
        1 for q in common if multi[q].get("numeric_match") is True
    )
    single_numeric = sum(
        1 for q in common if single[q].get("numeric_match") is True
    )
    multi_page = sum(1 for q in common if multi[q].get("page_match") is True)
    single_page = sum(1 for q in common if single[q].get("page_match") is True)
    rows = [{
        "comparison": f"{m1_id} vs {n1_id}",
        "n": n,
        "multi_correct": _percent(multi_correct / n if n else None),
        "single_correct": _percent(single_correct / n if n else None),
        "delta_pp": round(
            100 * (multi_correct - single_correct) / n, 1
        ) if n else None,
        "multi_numeric": _percent(multi_numeric / n if n else None),
        "single_numeric": _percent(single_numeric / n if n else None),
        "multi_page": _percent(multi_page / n if n else None),
        "single_page": _percent(single_page / n if n else None),
        "both": both,
        "multi_only": multi_only,
        "single_only": single_only,
        "neither": neither,
        "mcnemar_p": round(_mcnemar_exact(multi_only, single_only), 4),
        "multi_tokens": round(_mean(multi[q].get("tokens_total") for q in common) or 0),
        "single_tokens": round(_mean(single[q].get("tokens_total") for q in common) or 0),
        "multi_ms": int(_percentile([multi[q].get("latency_ms") for q in common], 0.50) or 0),
        "single_ms": int(_percentile([single[q].get("latency_ms") for q in common], 0.50) or 0),
    }]
    _write_table("n1_ablation", rows, [
        ("comparison", "comparison"), ("n", "n"),
        ("multi_correct", "multi correct"), ("single_correct", "single correct"),
        ("delta_pp", "delta (pp)"),
        ("multi_numeric", "multi numeric"), ("single_numeric", "single numeric"),
        ("multi_page", "multi page"), ("single_page", "single page"),
        ("both", "both"),
        ("multi_only", "multi only"), ("single_only", "single only"),
        ("neither", "neither"), ("mcnemar_p", "McNemar p"),
        ("multi_tokens", "multi tokens/turn"), ("single_tokens", "single tokens/turn"),
        ("multi_ms", "multi p50 ms"), ("single_ms", "single p50 ms"),
    ], out)


def ledger_table(out: Path) -> None:
    from src.services import cost_ledger

    entries = cost_ledger.read()
    by_kind: dict[str, float] = defaultdict(float)
    by_model: dict[str, float] = defaultdict(float)
    for entry in entries:
        by_kind[entry.get("kind") or "?"] += float(entry.get("usd") or 0)
        by_model[entry.get("model") or "?"] += float(entry.get("usd") or 0)

    rows = [
        {"bucket": f"kind:{kind}", "entries": sum(
            1 for entry in entries if (entry.get("kind") or "?") == kind
        ), "usd": round(usd, 6)}
        for kind, usd in sorted(by_kind.items())
    ] + [
        {"bucket": f"model:{model}", "entries": sum(
            1 for entry in entries if (entry.get("model") or "?") == model
        ), "usd": round(usd, 6)}
        for model, usd in sorted(by_model.items())
    ]
    rows.append({
        "bucket": "total",
        "entries": len(entries),
        "usd": round(sum(by_kind.values()), 6),
    })
    _write_table("ledger", rows, [
        ("bucket", "bucket"), ("entries", "entries"), ("usd", "USD"),
    ], out)


def abstention_matrix(runs: dict[str, dict[str, Any]], out: Path) -> None:
    """The prompt x architecture 2x2 on the seven absent-year questions.

    Each run contributes one cell. ``strict`` is the graded ``correct`` flag
    (an abstention phrase and no money figure), ``hedged`` says the figure was
    not found and then supplies another period's figure, ``answered`` never
    abstains, and ``failed`` is a request that returned an error. Failed turns
    are kept in the table rather than dropped, because a cell with three
    failures is not the same measurement as a cell with seven answers.
    """
    rows = []
    cells: dict[tuple[str, str], dict[str, dict[str, Any]]] = {}
    for run_id, run in sorted(runs.items()):
        turns = [
            turn
            for turn in run["turns"]
            if turn.get("suite") == "abstention" and not turn.get("warmup")
        ]
        if not turns:
            continue
        agent = (run["manifest"].get("agent") or "multi").lower()
        architecture = "pipeline" if agent in {"multi", "m1"} else "single"
        prompt = run["manifest"].get("prompt_variant")
        if not prompt:
            # Before the variant existed, the pipeline ran the weak prompt and
            # the single agent carried the no-memory line.
            prompt = "weak" if architecture == "pipeline" else "strict"
        cell = cells.setdefault((architecture, prompt), {})
        for turn in turns:
            question_id = turn.get("question_id")
            existing = cell.get(question_id)
            # A retry that succeeds replaces the failed turn it re-ran; a
            # second success is ignored so a question cannot be counted twice.
            if existing is None or (existing.get("error") and not turn.get("error")):
                cell[question_id] = {**turn, "run_id": run_id}
    for (architecture, prompt), cell in cells.items():
        turns = list(cell.values())
        strict = sum(1 for turn in turns if turn.get("correct"))
        failed = sum(1 for turn in turns if turn.get("error"))
        hedged = sum(
            1
            for turn in turns
            if not turn.get("error")
            and turn.get("abstained")
            and not turn.get("correct")
        )
        answered = sum(
            1
            for turn in turns
            if not turn.get("error") and not turn.get("abstained")
        )
        rows.append({
            "architecture": architecture,
            "prompt": prompt,
            "run": ", ".join(sorted({turn["run_id"] for turn in turns})),
            "n": len(turns),
            "strict": strict,
            "hedged": hedged,
            "answered": answered,
            "failed": failed,
        })
    if not rows:
        return
    order = {"pipeline": 0, "single": 1}
    prompt_order = {"weak": 0, "strict": 1}
    rows.sort(key=lambda row: (
        order.get(row["architecture"], 9),
        prompt_order.get(row["prompt"], 9),
    ))
    _write_table("abstention_2x2", rows, [
        ("architecture", "architecture"),
        ("prompt", "prompt"),
        ("run", "run"),
        ("n", "n"),
        ("strict", "strict abstention"),
        ("hedged", "says not found, gives a figure"),
        ("answered", "answered instead"),
        ("failed", "request failed"),
    ], out)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs", nargs="*", default=None)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args()

    runs = _load_runs(args.runs)
    if not runs:
        print(f"no run records under {RUNS}")
        return 1

    m1_tables(runs, args.out)
    m3_table(runs, args.out)
    m2_table(runs, args.out)
    m4_table(runs, args.out)
    n1_table(runs, args.out)
    abstention_matrix(runs, args.out)
    ledger_table(args.out)
    print(f"wrote tables for {len(runs)} run(s) -> {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
