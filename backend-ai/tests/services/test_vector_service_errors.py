"""Regression tests for VectorService failure behaviour."""

from uuid import uuid4

import pytest

from src.config import get_settings
from src.services import vector_service as vs


def _use_env(monkeypatch, value):
    monkeypatch.setenv("APP_ENV", value)
    get_settings.cache_clear()


class _ZeroEmbedder:
    def embed_query(self, _text):
        return [0.0] * 768


class _BrokenEmbedder:
    def embed_query(self, _text):
        raise RuntimeError("ollama is down")


def test_embed_text_raises_in_experiment_mode(monkeypatch):
    _use_env(monkeypatch, "experiment")
    service = vs.VectorService()
    monkeypatch.setattr(vs, "get_embeddings", lambda: _BrokenEmbedder())

    with pytest.raises(vs.RetrievalError):
        service._embed_text("hello")


def test_embed_text_rejects_zero_vector_in_experiment_mode(monkeypatch):
    _use_env(monkeypatch, "experiment")
    service = vs.VectorService()
    monkeypatch.setattr(vs, "get_embeddings", lambda: _ZeroEmbedder())

    with pytest.raises(vs.RetrievalError):
        service._embed_text("hello")


def test_embed_text_keeps_fallback_in_development(monkeypatch):
    _use_env(monkeypatch, "development")
    service = vs.VectorService()
    monkeypatch.setattr(vs, "get_embeddings", lambda: _BrokenEmbedder())

    assert service._embed_text("hello") == [0.0] * get_settings().embedding_dim


def test_search_returns_empty_in_development(monkeypatch):
    _use_env(monkeypatch, "development")
    service = vs.VectorService()
    monkeypatch.setattr(service, "_get_client", lambda: object())
    monkeypatch.setattr(service, "_embed_text", lambda _text: [0.1] * 768)

    assert service.search_company_filings(uuid4(), "revenue") == []


def test_search_raises_in_experiment_mode(monkeypatch):
    _use_env(monkeypatch, "experiment")
    service = vs.VectorService()
    monkeypatch.setattr(service, "_get_client", lambda: object())
    monkeypatch.setattr(service, "_embed_text", lambda _text: [0.1] * 768)

    with pytest.raises(vs.RetrievalError):
        service.search_company_filings(uuid4(), "revenue")


def test_health_check_flags_zero_vector(monkeypatch):
    _use_env(monkeypatch, "development")
    service = vs.VectorService()
    monkeypatch.setattr(vs, "get_embeddings", lambda: _ZeroEmbedder())

    health = service.health_check()

    assert health["ok"] is False
    assert health["norm"] == 0.0


class _CapturingClient:
    """Records the query_points call and returns no hits."""

    def __init__(self):
        self.kwargs = None

    def query_points(self, **kwargs):
        self.kwargs = kwargs
        return type("Response", (), {"points": []})()


def _capture(monkeypatch, **call_kwargs):
    service = vs.VectorService()
    client = _CapturingClient()
    monkeypatch.setattr(service, "_get_client", lambda: client)
    monkeypatch.setattr(service, "_embed_text", lambda _text: [0.1] * 768)
    service.search_company_filings(uuid4(), "revenue", **call_kwargs)
    return client.kwargs


def test_dense_candidates_are_fetched_beyond_the_requested_limit(monkeypatch):
    """The lexical reranker needs a pool; asking Qdrant for 5 defeats it."""
    kwargs = _capture(monkeypatch)

    assert kwargs["limit"] == 50


def test_filing_type_filter_uses_match_any(monkeypatch):
    """qdrant-client >= 1.15 rejects MatchValue(any=...); it must be MatchAny."""
    kwargs = _capture(monkeypatch, filing_types=["Annual_Report"])

    condition = kwargs["query_filter"].must[1]
    assert condition.key == "filing_type"
    assert condition.match.any == ["annual_report"]


def test_filing_types_are_case_and_separator_insensitive(monkeypatch):
    kwargs = _capture(
        monkeypatch,
        filing_types=[" Annual Report ", "Quarterly-Results", ""],
    )

    assert kwargs["query_filter"].must[1].match.any == [
        "annual_report",
        "quarterly_results",
    ]


def test_no_filing_filter_when_types_are_empty(monkeypatch):
    kwargs = _capture(monkeypatch, filing_types=[])

    assert len(kwargs["query_filter"].must) == 1


def test_filing_types_that_normalise_to_nothing_are_ignored(monkeypatch):
    kwargs = _capture(monkeypatch, filing_types=["  "])

    assert len(kwargs["query_filter"].must) == 1


def test_normalise_filing_types_deduplicates():
    assert vs.normalise_filing_types(["Annual Report", "annual_report"]) == [
        "annual_report"
    ]


def test_year_filter_is_added_as_an_integer_match(monkeypatch):
    kwargs = _capture(monkeypatch, year=2025)

    condition = kwargs["query_filter"].must[1]
    assert condition.key == "year"
    assert condition.match.value == 2025


def test_year_and_filing_type_filters_combine(monkeypatch):
    kwargs = _capture(monkeypatch, filing_types=["annual_report"], year=2026)

    keys = [condition.key for condition in kwargs["query_filter"].must]
    assert keys == ["company_id", "filing_type", "year"]
    assert kwargs["query_filter"].must[2].match.value == 2026


def test_no_year_filter_when_year_is_omitted(monkeypatch):
    kwargs = _capture(monkeypatch, filing_types=["annual_report"])

    assert "year" not in [condition.key for condition in kwargs["query_filter"].must]
