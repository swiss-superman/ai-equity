"""The document sub-agent is mounted only when a document is in scope.

The G2 failure was a routing one: with no upload, the orchestrator sent a
filing question to ``doc-insight``, which had nothing to read. Excluding it
when there is no upload, path, or URL removes that branch deterministically.
"""

import uuid

import pytest

from src.agents import orchestrator
from src.agents.subagents import get_all_subagents
from src.domains.chat.service import _document_in_scope


@pytest.fixture(autouse=True)
def _clear_agent_cache():
    orchestrator._agents.clear()
    yield
    orchestrator._agents.clear()


@pytest.mark.parametrize(
    "query",
    [
        "What was Reliance Industries' revenue growth in the latest annual report?",
        "Summarise the Q2 results for TCS",
        "How is Infosys doing?",
    ],
)
def test_no_upload_and_no_reference_means_no_document_agent(query):
    assert _document_in_scope(query, None) is False


@pytest.mark.parametrize(
    "query",
    [
        "Summarise https://example.com/ar.pdf",
        "Analyse uploads/filings/reliance_annual_report_e2e.txt",
        "What is in report.PDF?",
        "Read deck.pptx",
    ],
)
def test_an_explicit_reference_keeps_the_document_agent(query):
    assert _document_in_scope(query, None) is True


def test_an_upload_id_always_keeps_the_document_agent():
    assert _document_in_scope("summarise this", uuid.uuid4()) is True


def test_subagent_list_can_exclude_doc_insight():
    names = {spec["name"] for spec in get_all_subagents(include_doc_insight=False)}

    assert "doc-insight" not in names
    assert {"company-analysis", "comparison", "portfolio", "news-sentiment"} <= names


def test_default_subagent_list_still_includes_doc_insight():
    names = {spec["name"] for spec in get_all_subagents()}

    assert "doc-insight" in names


def test_both_agent_variants_are_cached_separately():
    without = orchestrator.build_research_agent(include_doc_insight=False)
    with_doc = orchestrator.build_research_agent(include_doc_insight=True)

    assert without is not with_doc
    assert orchestrator.build_research_agent(include_doc_insight=False) is without
    assert orchestrator.build_research_agent(include_doc_insight=True) is with_doc
