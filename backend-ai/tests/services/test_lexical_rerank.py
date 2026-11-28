"""Lexical reranking must lift the statement row, and stay out of the way."""

from src.services import lexical_rerank as lr


def test_fy_is_searchable_as_the_year_printed_on_the_page():
    tokens = lr.tokenise("What did Axis Bank report in FY2025?")

    assert "2025" in tokens
    assert "fy2025" in tokens
    assert "what" not in tokens


def test_bm25_prefers_the_row_that_prints_the_metric():
    documents = [
        "Revenue from operations 61,469 60,469",
        "Total Income 155,916.86 137,989.36",
        "Number of employees 1,000",
    ]

    scores = lr.bm25_scores("consolidated total income", documents)

    assert scores[1] == max(scores)
    assert scores[1] > scores[0]


def test_rerank_moves_the_metric_row_above_a_better_dense_match():
    hits = [
        {
            "text": "A blueprint for sustainable value creation",
            "score": 0.91,
            "chunk_id": "a",
        },
        {
            "text": "Total Income 155,916.86 137,989.36",
            "score": 0.72,
            "chunk_id": "b",
        },
        {
            "text": "Operating Costs 47,180 46,279",
            "score": 0.70,
            "chunk_id": "c",
        },
    ]

    ranked = lr.rerank("consolidated total income", hits, limit=2)

    assert [hit["chunk_id"] for hit in ranked] == ["b", "a"]
    assert ranked[0]["dense_score"] == 0.72
    assert ranked[0]["score"] > ranked[1]["score"]


def test_a_paraphrase_with_no_lexical_overlap_keeps_dense_order():
    hits = [
        {"text": "alpha beta", "score": 0.9, "chunk_id": "a"},
        {"text": "gamma delta", "score": 0.8, "chunk_id": "b"},
        {"text": "epsilon zeta", "score": 0.7, "chunk_id": "c"},
    ]

    ranked = lr.rerank("how much did it earn", hits, limit=3)

    assert [hit["chunk_id"] for hit in ranked] == ["a", "b", "c"]


def test_rerank_never_returns_more_than_the_limit_or_loses_payload():
    hits = [
        {"text": f"row {index}", "score": 1.0 - index / 10, "chunk_id": str(index)}
        for index in range(5)
    ]

    ranked = lr.rerank("row", hits, limit=3)

    assert len(ranked) == 3
    assert all("chunk_id" in hit and "text" in hit for hit in ranked)
