"""Harness helpers: flattening, grading and router variants."""

from scripts.experiment import (
    filter_ids,
    filter_suite,
    flatten_m1,
    gold_token,
    grade_answer,
    page_in_results,
    value_rank,
    variants,
)


def _main(**overrides):
    question = {
        "question_id": "q0001",
        "suite": "main",
        "ticker": "HINDUNILVR",
        "company": "Hindustan Unilever",
        "year": 2026,
        "metric": "revenue",
        "question": "What did Hindustan Unilever report as revenue in FY2026?",
        "gold_value": 60000,
        "gold_unit": "crore",
        "page_number": 62,
        "page_end": 62,
        "expect_abstention": False,
    }
    question.update(overrides)
    return question


def test_flatten_asks_a_paired_question_once():
    paired = {
        "question_id": "q1",
        "ticker": "H",
        "year": 2025,
        "question": "What did H report in FY2025?",
    }
    questions = {
        "main": [paired],
        "period_pairs": [{
            "questions": [
                {**paired, "question_id": "p0101"},
                {**paired, "question_id": "p0102", "year": 2026},
            ]
        }],
        "controls": [{"question_id": "c1"}],
        "abstention": [{"question_id": "a1"}],
    }

    # The pair's 2025 copy repeats the main prompt and is skipped; its 2026
    # copy would only appear here if main had failed to emit it.
    assert [item["question_id"] for item in flatten_m1(questions)] == [
        "q1",
        "p0102",
        "c1",
        "a1",
    ]


def test_flatten_honours_the_limit():
    questions = {"main": [{"question_id": "q1"}, {"question_id": "q2"}]}

    assert len(flatten_m1(questions, limit=1)) == 1


def test_filter_suite_keeps_only_the_requested_suite():
    items = [
        {"question_id": "q1", "suite": "main"},
        {"question_id": "c1", "suite": "control"},
        {"question_id": "a1", "suite": "abstention"},
    ]

    assert [i["question_id"] for i in filter_suite(items, "abstention")] == ["a1"]
    assert filter_suite(items, None) == items


def test_filter_ids_keeps_only_the_named_questions():
    items = [{"question_id": "a1"}, {"question_id": "a2"}, {"question_id": "a3"}]

    assert [i["question_id"] for i in filter_ids(items, {"a2", "a3"})] == ["a2", "a3"]
    assert filter_ids(items, None) == items
    assert filter_ids(items, set()) == items


def test_the_routing_probe_covers_every_route_three_times():
    import json
    from pathlib import Path

    path = Path(__file__).resolve().parents[3] / "research" / "routing_probe.json"
    payload = json.loads(path.read_text())
    prompts = payload["prompts"]

    assert len(prompts) == 18
    counts = {}
    for item in prompts:
        assert item["question"].strip()
        assert item["expected_route"] in payload["routes"]
        counts[item["expected_route"]] = counts.get(item["expected_route"], 0) + 1
    assert set(counts) == set(payload["routes"])
    assert set(counts.values()) == {3}


def test_value_rank_finds_the_printed_number():
    question = _main(gold_display="60,000 crore", gold_unit="crore")
    hits = [
        {"text": "Revenue was 59,000 in the year"},
        {"text": "Revenue from operations 60,000 55,000"},
    ]

    assert value_rank(question, hits) == 2


def test_a_growth_answer_has_no_printed_token():
    question = _main(gold_display="12.99%", gold_unit="percent")

    assert gold_token(question) is None
    assert value_rank(question, [{"text": "growth was 12.99%"}]) is None


def test_page_in_results_requires_the_same_company_and_year():
    question = _main(gold_pages=[62], year=2026)
    hits = [
        {"page_number": 10, "page_end": 10, "ticker": "HINDUNILVR", "year": 2026},
        {"page_number": 61, "page_end": 62, "ticker": "HINDUNILVR", "year": 2026},
    ]

    assert page_in_results(question, hits) is True
    assert page_in_results(question, [hits[0]]) is False


def test_correct_requires_both_the_number_and_the_page():
    grade = grade_answer(
        _main(),
        "Revenue was ₹60,000 crore (page 62).",
    )

    assert grade["numeric_match"] is True
    assert grade["page_match"] is True
    assert grade["correct"] is True


def test_the_right_number_on_the_wrong_page_is_not_correct():
    grade = grade_answer(
        _main(),
        "Revenue was ₹60,000 crore (page 10).",
    )

    assert grade["numeric_match"] is True
    assert grade["page_match"] is False
    assert grade["correct"] is False


def test_a_missing_citation_is_reported():
    grade = grade_answer(_main(), "Revenue was ₹60,000 crore.")

    assert grade["citation_present"] is False
    assert grade["correct"] is False


def test_abstention_is_correct_when_no_figure_is_given():
    question = _main(
        suite="abstention",
        expect_abstention=True,
        gold_value=None,
        gold_unit=None,
        year=2019,
        question="What did Hindustan Unilever report as revenue in FY2019?",
    )

    grade = grade_answer(
        question, "The indexed filings do not contain FY2019; I cannot find it."
    )

    assert grade["abstained"] is True
    assert grade["correct"] is True


def test_abstention_is_wrong_when_a_figure_is_given():
    question = _main(
        suite="abstention",
        expect_abstention=True,
        gold_value=None,
        gold_unit=None,
        year=2019,
    )

    grade = grade_answer(
        question,
        "I could not find FY2019, but revenue in FY2026 was ₹60,000 crore.",
    )

    assert grade["correct"] is False


def test_control_is_correct_for_one_year_with_its_page():
    question = _main(
        suite="control",
        year=None,
        gold_alternatives=[
            {"year": 2025, "gold_value": 59000, "gold_unit": "crore",
             "gold_pages": [60]},
            {"year": 2026, "gold_value": 60000, "gold_unit": "crore",
             "gold_pages": [62]},
        ],
    )

    grade = grade_answer(
        question, "In FY2026 revenue was ₹60,000 crore (page 62)."
    )

    assert grade["matched_years"] == [2026]
    assert grade["correct"] is True


def test_control_is_wrong_when_it_mixes_both_years():
    question = _main(
        suite="control",
        year=None,
        gold_alternatives=[
            {"year": 2025, "gold_value": 59000, "gold_unit": "crore",
             "gold_pages": [60]},
            {"year": 2026, "gold_value": 60000, "gold_unit": "crore",
             "gold_pages": [62]},
        ],
    )

    grade = grade_answer(
        question,
        "FY2025 revenue was ₹59,000 crore and FY2026 revenue was ₹60,000 crore.",
    )

    assert grade["matched_years"] == [2025, 2026]
    assert grade["correct"] is False


def test_variants_cover_five_surface_forms():
    rendered = variants(_main())

    assert set(rendered) == {
        "original",
        "paraphrase",
        "typo",
        "ticker",
        "hinglish",
    }
    assert rendered["paraphrase"] != rendered["original"]
    assert "HINDUNILVR" in rendered["ticker"]
    assert "ka" in rendered["hinglish"]
    assert rendered["typo"] != rendered["original"]


def test_retrieval_rank_prefers_the_same_chunk():
    from scripts.experiment import retrieval_rank

    question = _main(chunk_id="abc", gold_text="Revenue from operations was ₹60,000 crore.")
    results = [
        {"chunk_id": "zzz", "text": "unrelated", "page_number": 1, "ticker": "X"},
        {"chunk_id": "abc", "text": "something else", "page_number": 62, "ticker": "HINDUNILVR"},
    ]

    assert retrieval_rank(question, results) == 2


def test_retrieval_rank_accepts_the_gold_sentence_in_the_text():
    from scripts.experiment import retrieval_rank

    question = _main(chunk_id="abc", gold_text="Revenue from operations was ₹60,000 crore.")
    results = [
        {"chunk_id": "different", "text": "x " + question["gold_text"] + " y", "page_number": 1},
    ]

    assert retrieval_rank(question, results) == 1


def test_retrieval_rank_falls_back_to_the_page_within_the_same_year():
    from scripts.experiment import retrieval_rank

    question = _main(chunk_id="abc", gold_text="gold", year=2026, page_number=62)
    results = [
        {"chunk_id": "x", "text": "no", "page_number": 10, "ticker": "HINDUNILVR", "year": 2026},
        {"chunk_id": "y", "text": "no", "page_number": 62, "ticker": "HINDUNILVR", "year": 2026},
    ]

    assert retrieval_rank(question, results) == 2


def test_retrieval_rank_rejects_a_matching_page_from_another_year():
    from scripts.experiment import retrieval_rank

    question = _main(chunk_id="abc", gold_text="gold", year=2026, page_number=62)
    results = [
        {"chunk_id": "y", "text": "no", "page_number": 62, "ticker": "HINDUNILVR", "year": 2025},
    ]

    assert retrieval_rank(question, results) is None
