"""Chunking must not fragment at every mention of a section name.

A 236-page HUL annual report produced 876 chunks averaging 318 words, with 64%
of them labelled ``financial_statements``, because ``Financial Statements``
occurs 219 times in the text and every occurrence restarted the chunk stride.
Headings now come from font size and only label chunks; they no longer cut
them.
"""

import types

from src.etl.document_processor import DocumentProcessor
from src.etl.text_processor import SemanticChunker


def _line(text, size, top, x0=10):
    return [
        {"text": char, "size": size, "top": top, "x0": x0 + index}
        for index, char in enumerate(text)
    ]


def _page(chars):
    return types.SimpleNamespace(chars=chars)


# --- heading detection -----------------------------------------------------


def test_a_large_short_line_is_a_heading():
    chars = (
        _line("Corporate Governance Report", 13, 50)
        + _line("body text that is small", 8, 70)
        + _line("more body text here", 8, 90)
    )

    assert DocumentProcessor._page_headings(_page(chars)) == [
        "Corporate Governance Report"
    ]


def test_body_sized_lines_are_not_headings():
    chars = _line("this is ordinary body text", 8, 50)

    assert DocumentProcessor._page_headings(_page(chars)) == []


def test_numeric_rows_are_not_headings():
    chars = _line("2024 2025 2026 2027", 13, 50)

    assert DocumentProcessor._page_headings(_page(chars)) == []


def test_a_single_word_is_not_a_heading():
    chars = _line("OVERVIEW", 20, 50)

    assert DocumentProcessor._page_headings(_page(chars)) == []


def test_a_wrapped_heading_is_merged():
    chars = (
        _line("Report of Board of Directors and", 18, 50)
        + _line("Management Discussion and Analysis", 18, 72)
        + _line("ordinary body text on the page", 8, 100)
        + _line("another line of ordinary text", 8, 118)
        + _line("a third line of body copy here", 8, 136)
        + _line("and a fourth line of body text", 8, 154)
    )

    assert DocumentProcessor._page_headings(_page(chars)) == [
        "Report of Board of Directors and Management Discussion and Analysis"
    ]


def test_a_page_without_characters_has_no_headings():
    assert DocumentProcessor._page_headings(types.SimpleNamespace()) == []


# --- chunking --------------------------------------------------------------


def test_repeated_mentions_do_not_multiply_chunks():
    words = ["filler"] * 2000
    for index in range(0, 2000, 50):
        words[index:index + 2] = ["Financial", "Statements"]
    pages = [{"page_number": 5, "text": " ".join(words)}]

    chunks = SemanticChunker(chunk_size=100, overlap=0).chunk_pages(pages)

    # 2000 words at a 100-word stride, regardless of the 40 mentions.
    assert len(chunks) == 20
    assert all(len(chunk["text"].split()) == 100 for chunk in chunks)


def test_section_changes_at_most_once_per_heading():
    words = ["filler"] * 2000
    for index in range(0, 2000, 50):
        words[index:index + 2] = ["Financial", "Statements"]
    pages = [{"page_number": 5, "text": " ".join(words)}]

    chunks = SemanticChunker(chunk_size=100, overlap=0).chunk_pages(pages)

    changes = [
        index
        for index in range(1, len(chunks))
        if chunks[index]["section"] != chunks[index - 1]["section"]
    ]
    assert len(changes) <= 1


def test_headings_from_the_page_label_the_chunks():
    pages = [
        {"page_number": 1, "text": "intro " * 50, "headings": ["Corporate Overview"]},
        {"page_number": 2, "text": "more " * 50},
        {"page_number": 3, "text": "gov " * 50, "headings": ["Corporate Governance Report"]},
    ]

    chunks = SemanticChunker(chunk_size=50, overlap=0).chunk_pages(pages)

    assert [chunk["section"] for chunk in chunks] == [
        "corporate_overview",
        "corporate_overview",
        "corporate_governance",
    ]


def test_a_known_heading_maps_to_the_canonical_section_name():
    pages = [{
        "page_number": 7,
        "text": "text " * 20,
        "headings": [
            "Report of Board of Directors and Management Discussion and Analysis"
        ],
    }]

    chunks = SemanticChunker(chunk_size=50, overlap=0).chunk_pages(pages)

    assert {chunk["section"] for chunk in chunks} == {
        "management_discussion_and_analysis"
    }


def test_page_headings_beat_in_text_mentions():
    text = " ".join(["financial statements"] * 60)
    pages = [{
        "page_number": 9,
        "text": text,
        "headings": ["Management Discussion and Analysis"],
    }]

    chunks = SemanticChunker(chunk_size=50, overlap=0).chunk_pages(pages)

    assert {chunk["section"] for chunk in chunks} == {
        "management_discussion_and_analysis"
    }


def test_pages_before_the_first_heading_are_general():
    pages = [{"page_number": 1, "text": "cover " * 30}]

    chunks = SemanticChunker(chunk_size=50, overlap=0).chunk_pages(pages)

    assert {chunk["section"] for chunk in chunks} == {"general"}


def test_chunk_text_does_not_fragment_either():
    text = " ".join(["Business Overview"] + ["word"] * 98)

    chunks = SemanticChunker(chunk_size=50, overlap=0).chunk_text(text)

    assert len(chunks) == 2
    assert chunks[0]["section"] == "business_overview"


def test_a_single_chunk_that_contains_the_first_heading_takes_it():
    text = "Annual Report 2025 Management Discussion and Analysis revenue grew 20%."

    chunks = SemanticChunker(chunk_size=100, overlap=0).chunk_text(text)

    assert len(chunks) == 1
    assert chunks[0]["section"] == "management_discussion_and_analysis"


def test_a_chunk_entirely_before_a_heading_stays_general():
    text = " ".join(["cover"] * 20) + " Management Discussion and Analysis revenue"

    chunks = SemanticChunker(chunk_size=10, overlap=0).chunk_text(text)

    assert chunks[0]["section"] == "general"
    assert chunks[2]["section"] == "management_discussion_and_analysis"
