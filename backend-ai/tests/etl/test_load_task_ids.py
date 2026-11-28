"""Regression tests for deterministic Qdrant point ids."""

import pytest

from src.etl.load_task import ETLLoadTask


class _FakeQdrant:
    def __init__(self, fail=False):
        self.fail = fail
        self.upserts = []

    def upsert(self, collection_name, points):
        if self.fail:
            raise RuntimeError("qdrant unavailable")
        self.upserts.append([point.id for point in points])


def _chunks():
    return [
        {
            "chunk_id": "chunk-a",
            "filing_id": "filing-1",
            "text": "first",
            "embedding": [0.1, 0.2, 0.3],
        },
        {
            "chunk_id": "chunk-b",
            "filing_id": "filing-1",
            "text": "second",
            "embedding": [0.4, 0.5, 0.6],
        },
    ]


def _service(monkeypatch, client):
    service = ETLLoadTask()
    monkeypatch.setattr(service, "_get_qdrant", lambda: client)
    monkeypatch.setattr(service, "_ensure_collection", lambda vector_size=768: None)
    return service


def test_same_chunks_get_same_point_ids(monkeypatch):
    client = _FakeQdrant()
    service = _service(monkeypatch, client)

    assert service.load_chunks(_chunks()) == 2
    first_ids = client.upserts[0]

    assert service.load_chunks(_chunks()) == 2
    second_ids = client.upserts[1]

    assert first_ids == second_ids
    assert len(set(first_ids)) == 2


def test_different_filings_get_different_ids(monkeypatch):
    client = _FakeQdrant()
    service = _service(monkeypatch, client)

    service.load_chunks(_chunks())
    other = _chunks()
    for chunk in other:
        chunk["filing_id"] = "filing-2"
    service.load_chunks(other)

    assert set(client.upserts[0]).isdisjoint(client.upserts[1])


def test_duplicate_chunk_text_keeps_distinct_ids(monkeypatch):
    """Identical text in two places must not collapse into one point."""
    client = _FakeQdrant()
    service = _service(monkeypatch, client)

    chunks = [
        {"chunk_id": "same", "filing_id": "f1", "start_position": 0, "text": "x", "embedding": [0.1]},
        {"chunk_id": "same", "filing_id": "f1", "start_position": 512, "text": "x", "embedding": [0.1]},
    ]

    assert service.load_chunks(chunks) == 2
    assert len(set(client.upserts[0])) == 2


def test_upsert_failure_propagates(monkeypatch):
    client = _FakeQdrant(fail=True)
    service = _service(monkeypatch, client)

    with pytest.raises(RuntimeError, match="qdrant unavailable"):
        service.load_chunks(_chunks())
