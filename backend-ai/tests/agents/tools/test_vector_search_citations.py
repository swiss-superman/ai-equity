"""The retrieval tools must record their hits for structured citations."""

import uuid

import pytest

from src.agents.tools import vector_search
from src.services import citation_collector as cc
from src.services import vector_service


class _DummyDB:
    def close(self):
        pass


class _FakeService:
    def search_company_filings(self, **_kwargs):
        return [
            {
                "text": "Revenue has grown by 20% to ₹80,000 Cr.",
                "score": 0.74,
                "filing_id": "f1",
                "filing_type": "annual_report",
                "company": "Reliance Industries",
                "section": "management_discussion_and_analysis",
                "page_number": 1,
                "page_end": 1,
            }
        ]


@pytest.fixture(autouse=True)
def _clean_context():
    cc.reset()
    yield
    cc.reset()


@pytest.fixture
def patched(monkeypatch):
    monkeypatch.setattr(vector_search, "get_db", lambda: iter([_DummyDB()]))
    monkeypatch.setattr(vector_search, "resolve_company_id", lambda _cid, _db: uuid.uuid4())
    monkeypatch.setattr(vector_service, "VectorService", lambda: _FakeService())


def test_search_filings_records_a_citation(patched):
    token = cc.start_collection()
    try:
        hits = vector_search.search_filings.invoke(
            {"company_id": "RELIANCE", "query": "revenue growth"}
        )
    finally:
        sources = cc.stop_collection(token)

    assert len(hits) == 1
    assert len(sources) == 1
    assert sources[0]["type"] == "filing"
    assert sources[0]["page_number"] == 1
    assert "20%" in sources[0]["text"]


def test_search_filings_still_works_without_a_collection(patched):
    hits = vector_search.search_filings.invoke(
        {"company_id": "RELIANCE", "query": "revenue growth"}
    )

    assert len(hits) == 1


def test_empty_results_are_not_recorded(monkeypatch):
    class _Empty(_FakeService):
        def search_company_filings(self, **_kwargs):
            return []

    monkeypatch.setattr(vector_search, "get_db", lambda: iter([_DummyDB()]))
    monkeypatch.setattr(vector_search, "resolve_company_id", lambda _cid, _db: uuid.uuid4())
    monkeypatch.setattr(vector_service, "VectorService", lambda: _Empty())

    token = cc.start_collection()
    try:
        vector_search.search_filings.invoke({"company_id": "X", "query": "y"})
    finally:
        sources = cc.stop_collection(token)

    assert sources == []
