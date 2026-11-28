"""Tests for the live G1 helper that must tolerate a missing collection."""

import pytest

from scripts.live_g1 import _count


class _MissingCollection:
    def count(self, **_kwargs):
        raise RuntimeError(
            "Not found: Collection `company_filings` doesn't exist!"
        )


class _ExistingCollection:
    def count(self, **_kwargs):
        return type("Result", (), {"count": 7})()


class _Broken:
    def count(self, **_kwargs):
        raise RuntimeError("connection refused")


def test_missing_collection_counts_as_zero():
    assert _count(_MissingCollection()) == 0


def test_existing_collection_count_passes_through():
    assert _count(_ExistingCollection()) == 7


def test_other_errors_still_raise():
    with pytest.raises(RuntimeError, match="connection refused"):
        _count(_Broken())
