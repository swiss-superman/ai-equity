"""Structured citations come from the retrieval tools, not the final text.

The orchestrator only sees the `task` tool's text, so the sources a turn used
have to be recorded where they are produced.
"""

import pytest

from src.services import citation_collector as cc


@pytest.fixture(autouse=True)
def _clean_context():
    cc.reset()
    yield
    cc.reset()


def _hit(**overrides):
    hit = {
        "text": "Revenue has grown by 20% to ₹80,000 Cr.",
        "score": 0.74,
        "filing_id": "f1",
        "filing_type": "annual_report",
        "filing_date": "2025-03-31",
        "company": "Reliance Industries",
        "section": "management_discussion_and_analysis",
        "page_number": 1,
        "page_end": 1,
    }
    hit.update(overrides)
    return hit


def test_record_is_a_noop_outside_a_collection():
    assert cc.record([_hit()], kind="filing") == []


def test_record_normalises_and_truncates():
    token = cc.start_collection()
    try:
        cc.record([_hit(text="x" * 1000)], kind="filing")
    finally:
        sources = cc.stop_collection(token)

    assert len(sources) == 1
    source = sources[0]
    assert source["type"] == "filing"
    assert source["page_number"] == 1
    assert source["company"] == "Reliance Industries"
    assert len(source["text"]) == cc.SNIPPET_CHARS
    assert source["id"]


def test_duplicate_hits_are_recorded_once():
    token = cc.start_collection()
    try:
        cc.record([_hit()], kind="filing")
        cc.record([_hit()], kind="filing")
        cc.record([_hit(text="different")], kind="filing")
    finally:
        sources = cc.stop_collection(token)

    assert len(sources) == 2


def test_error_entries_are_not_citations():
    token = cc.start_collection()
    try:
        cc.record([{"error": "No filings found"}], kind="filing")
    finally:
        sources = cc.stop_collection(token)

    assert sources == []


def test_collection_is_capped():
    token = cc.start_collection()
    try:
        cc.record(
            [_hit(text=f"chunk {i}") for i in range(cc.MAX_SOURCES + 5)],
            kind="filing",
        )
    finally:
        sources = cc.stop_collection(token)

    assert len(sources) == cc.MAX_SOURCES


def test_stop_resets_the_context():
    token = cc.start_collection()
    cc.stop_collection(token)

    assert not cc.collecting()


def test_upload_hits_are_typed_separately():
    token = cc.start_collection()
    try:
        cc.record(
            [{"text": "slide text", "score": 0.5, "page_number": 3, "slide_title": "Q2"}],
            kind="upload",
        )
    finally:
        sources = cc.stop_collection(token)

    assert sources[0]["type"] == "upload"
    assert sources[0]["page_number"] == 3
    assert sources[0]["slide_title"] == "Q2"
