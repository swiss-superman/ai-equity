"""The corpus indexer must select the right filings and resume safely."""

import uuid

from scripts.index_corpus import _already_indexed, _parse_only, _selected


class _Client:
    def __init__(self, count):
        self._count = count

    def count(self, **_kwargs):
        return type("Result", (), {"count": self._count})()


def _row(status="processed", model="text-embedding-3-small", dim=1536, chunks=10):
    from src.db.models import Filing

    return Filing(
        id=uuid.uuid4(),
        status=status,
        metadata_={
            "embedding_model": model,
            "embedding_dim": dim,
            "chunk_count": chunks,
        },
    )


def _filing(ticker="HINDUNILVR", year=2025):
    return {"ticker": ticker, "fiscal_year": year}


def test_parse_only_accepts_ticker_and_fiscal_year():
    assert _parse_only(["HINDUNILVR:FY2025", "idea:2026"]) == [
        ("HINDUNILVR", 2025),
        ("IDEA", 2026),
    ]


def test_parse_only_accepts_comma_separated_values():
    assert _parse_only(["ONGC, MARUTI:FY2026"]) == [
        ("ONGC", None),
        ("MARUTI", 2026),
    ]


def test_parse_only_rejects_a_non_numeric_year():
    try:
        _parse_only(["ONGC:FYXX"])
    except SystemExit as exc:
        assert "cannot parse fiscal year" in str(exc)
    else:
        raise AssertionError("expected SystemExit")


def test_no_specs_selects_everything():
    assert _selected(_filing(), []) is True


def test_ticker_without_a_year_selects_both_years():
    specs = _parse_only(["HINDUNILVR"])

    assert _selected(_filing(year=2025), specs) is True
    assert _selected(_filing(year=2026), specs) is True
    assert _selected(_filing(ticker="IDEA"), specs) is False


def test_ticker_with_a_year_selects_only_that_year():
    specs = _parse_only(["HINDUNILVR:FY2025"])

    assert _selected(_filing(year=2025), specs) is True
    assert _selected(_filing(year=2026), specs) is False


def test_a_processed_filing_with_matching_points_is_skipped():
    row = _row()

    assert _already_indexed(row, _Client(10), "text-embedding-3-small", 1536)


def test_a_pending_filing_is_not_skipped():
    assert not _already_indexed(
        _row(status="pending"), _Client(10), "text-embedding-3-small", 1536
    )


def test_a_different_embedding_model_is_not_skipped():
    assert not _already_indexed(
        _row(), _Client(10), "nomic-embed-text", 768
    )


def test_an_empty_collection_is_not_skipped():
    """After --recreate the row says processed but the points are gone."""
    assert not _already_indexed(
        _row(), _Client(0), "text-embedding-3-small", 1536
    )


def test_a_partial_point_count_is_not_skipped():
    assert not _already_indexed(
        _row(), _Client(4), "text-embedding-3-small", 1536
    )
