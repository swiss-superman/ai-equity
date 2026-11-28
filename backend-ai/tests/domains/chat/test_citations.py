"""Page citations must appear in the answer, not only in the JSON.

Observed: a correct answer about revenue growth said "in the latest annual
report" and never named a page, while all three retrieved hits carried
``page_number=1``. The paper claims page-level citations, so the answer has to
show one.
"""

import pytest

from src.domains.chat.citations import ensure_page_citations, mentions_page


def _filing(page=1, **overrides):
    source = {
        "type": "filing",
        "page_number": page,
        "section": "management_discussion_and_analysis",
        "filing_date": "2025-03-31",
        "text": "Revenue has grown by 20% to ₹80,000 Cr.",
    }
    source.update(overrides)
    return source


@pytest.mark.parametrize(
    "text",
    ["see page 1", "Page 12 says", "as shown on pp. 3-4", "quoted in p. 7"],
)
def test_page_references_are_detected(text):
    assert mentions_page(text)


@pytest.mark.parametrize(
    "text",
    [
        "on the next page",
        "the pages of the report",
        "turn the page",
        "no citation here",
        "",
    ],
)
def test_non_citations_are_ignored(text):
    assert not mentions_page(text)


def test_answer_with_a_page_is_left_alone():
    answer = "Revenue grew 20% to ₹80,000 Cr (page 1)."

    assert ensure_page_citations(answer, [_filing()]) == answer


def test_footer_is_added_when_the_prose_has_no_page():
    result = ensure_page_citations("Revenue grew 20% to ₹80,000 Cr.", [_filing()])

    assert result.startswith("Revenue grew 20% to ₹80,000 Cr.")
    assert "**Sources**" in result
    assert "page 1" in result
    assert "management discussion and analysis" in result
    assert "2025-03-31" in result


def test_pages_are_deduplicated_and_ordered():
    sources = [
        _filing(page=3),
        _filing(page=1),
        _filing(page=3, section="risk_factors"),
    ]

    result = ensure_page_citations("Answer.", sources)
    footer = result.split("**Sources**")[1]

    assert footer.count("page 1") == 1
    assert footer.count("page 3") == 1
    assert footer.index("page 1") < footer.index("page 3")


def test_hits_without_a_page_add_nothing():
    result = ensure_page_citations(
        "Answer.", [{"type": "filing", "text": "no page here"}]
    )

    assert result == "Answer."


def test_no_sources_means_no_footer():
    assert ensure_page_citations("Answer.", []) == "Answer."


def test_uploaded_documents_are_labelled():
    result = ensure_page_citations(
        "Slide says X.",
        [{"type": "upload", "page_number": 4, "slide_title": "Q2 Results"}],
    )

    assert "page 4" in result
    assert "Q2 Results" in result
    assert "[uploaded document]" in result


def test_an_empty_answer_still_gets_a_clean_footer():
    result = ensure_page_citations("", [_filing()])

    assert result.startswith("**Sources**")
    assert not result.startswith("\n")
