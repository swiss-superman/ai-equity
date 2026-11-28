"""Analysis helpers: counts, percentiles, and the paired comparison."""

from scripts.analyse import (
    _accuracy_rows,
    _mcnemar_exact,
    _percentile,
    m1_tables,
    m2_table,
)


def _turn(question_id="q1", suite="main", correct=True, **overrides):
    turn = {
        "question_id": question_id,
        "suite": suite,
        "ticker": "HINDUNILVR",
        "company": "Hindustan Unilever",
        "metric": "revenue",
        "correct": correct,
        "numeric_match": correct,
        "page_match": correct,
        "latency_ms": 1000,
        "tokens_in": 100,
        "tokens_out": 20,
        "cost_usd": 0.001,
        "error": None,
    }
    turn.update(overrides)
    return turn


def test_accuracy_skips_warmups_and_failed_turns():
    turns = [
        _turn("q1"),
        _turn("q2", warmup=True),
        _turn("q3", error="boom", correct=False),
        _turn("q4", correct=False),
    ]

    accuracy = _accuracy_rows(turns)

    assert accuracy["n"] == 2
    assert accuracy["correct"] == 1
    assert accuracy["accuracy"] == 0.5


def test_percentile_is_nearest_rank():
    assert _percentile([10, 20, 30, 40], 0.50) == 20
    assert _percentile([10, 20, 30, 40], 0.95) == 40
    assert _percentile([], 0.5) is None


def test_mcnemar_counts_only_discordant_pairs():
    assert _mcnemar_exact(0, 0) == 1.0
    assert _mcnemar_exact(5, 5) == 1.0
    assert _mcnemar_exact(9, 0) < 0.01


def test_m1_tables_are_written(tmp_path):
    runs = {
        "m1-test": {
            "manifest": {"suite": "m1", "agent": "multi"},
            "turns": [
                _turn("q1"),
                _turn("q2", correct=False, numeric_match=True, page_match=False),
                _turn("q3", suite="abstention", correct=True),
            ],
        }
    }

    m1_tables(runs, tmp_path)

    assert (tmp_path / "runs_summary.md").exists()
    assert (tmp_path / "runs_summary.csv").exists()
    assert (tmp_path / "m1-test_by_suite.md").exists()
    summary = (tmp_path / "runs_summary.md").read_text()
    assert "m1-test" in summary
    assert "66.7%" in summary


def test_m2_probe_turns_get_probe_tables(tmp_path):
    runs = {
        "m2-test": {
            "manifest": {"suite": "m2"},
            "turns": [
                {
                    "probe_id": "r01",
                    "question": "compare two companies",
                    "expected_route": "comparison",
                    "route": "comparison",
                    "agreement": True,
                },
                {
                    "probe_id": "r02",
                    "question": "compare two more",
                    "expected_route": "comparison",
                    "route": "portfolio",
                    "agreement": False,
                },
            ],
        }
    }

    m2_table(runs, tmp_path)

    probe = (tmp_path / "m2-test_probe.md").read_text()
    assert "r01" in probe
    assert "portfolio" in probe
    by_route = (tmp_path / "m2-test_probe_by_route.md").read_text()
    assert "comparison" in by_route
    assert "50.0%" in by_route
    assert "| all |" in by_route


def test_abstention_matrix_keeps_failed_requests(tmp_path):
    from scripts.analyse import abstention_matrix

    def abstention(qid, correct, abstained, error=None):
        return {
            "question_id": qid,
            "suite": "abstention",
            "correct": correct,
            "abstained": abstained,
            "error": error,
        }

    runs = {
        "m1-test": {
            "manifest": {"suite": "m1", "agent": "multi"},
            "turns": [
                abstention("a1", True, True),
                abstention("a2", False, True),
                abstention("a3", False, False),
            ],
        },
        "n1-test": {
            "manifest": {"suite": "n1", "agent": "single", "prompt_variant": "weak"},
            "turns": [
                abstention("a1", True, True),
                abstention("a2", False, False, error="HTTP 500"),
            ],
        },
    }

    abstention_matrix(runs, tmp_path)

    table = (tmp_path / "abstention_2x2.md").read_text()
    rows = [line for line in table.splitlines() if line.startswith("| pipeline") or line.startswith("| single")]
    assert rows[0].startswith("| pipeline | weak |")
    assert "| 3 | 1 | 1 | 1 | 0 |" in rows[0]
    assert rows[1].startswith("| single | weak |")
    assert "| 2 | 1 | 0 | 0 | 1 |" in rows[1]


def test_abstention_matrix_merges_a_retry_into_its_cell(tmp_path):
    from scripts.analyse import abstention_matrix

    def abstention(qid, correct, abstained, error=None):
        return {
            "question_id": qid,
            "suite": "abstention",
            "correct": correct,
            "abstained": abstained,
            "error": error,
        }

    runs = {
        "n1-test": {
            "manifest": {"suite": "n1", "agent": "single", "prompt_variant": "weak"},
            "turns": [
                abstention("a1", True, True),
                abstention("a2", False, False, error="HTTP 500"),
                abstention("a3", False, False, error="HTTP 500"),
            ],
        },
        "n1-test-retry": {
            "manifest": {"suite": "n1", "agent": "single", "prompt_variant": "weak"},
            "turns": [
                abstention("a2", True, True),
                abstention("a3", True, True),
            ],
        },
    }

    abstention_matrix(runs, tmp_path)

    table = (tmp_path / "abstention_2x2.md").read_text()
    row = [line for line in table.splitlines() if line.startswith("| single")][0]
    # One cell, three questions, no duplicate rows, no failures left.
    assert "| 3 | 3 | 0 | 0 | 0 |" in row
    assert "n1-test, n1-test-retry" in row


def test_period_pairs_need_both_years_right(tmp_path):
    runs = {
        "m1-test": {
            "manifest": {"suite": "m1", "agent": "multi"},
            "turns": [
                _turn("p0101", year=2025, pair_id="p01", correct=True),
                _turn("p0102", year=2026, pair_id="p01", correct=False),
            ],
        }
    }

    m1_tables(runs, tmp_path)

    table = (tmp_path / "m1-test_period_pairs.md").read_text()
    assert "p01" in table
    assert "False" in table
    assert "True" in table
