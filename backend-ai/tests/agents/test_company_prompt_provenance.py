"""Numbers must carry a period, and the ratio table is not the filing.

Observed failure: one answer said "20% ... for the fiscal year ending
December 31, 2025" and then listed "Revenue Growth YoY: 12%" under a heading
that claimed the ratios came "from the latest annual report". The period was
copied from the ratio row, the 12% from the old seed, and the attribution was
invented.
"""

import re

from src.agents.prompts.company import COMPANY_ANALYSIS_PROMPT


def _normalised():
    """Collapse the prompt's line wrapping so assertions can use phrases."""
    return re.sub(r"\s+", " ", COMPANY_ANALYSIS_PROMPT).lower()


def test_every_figure_must_use_a_tool_period():
    prompt = _normalised()

    assert "period_end" in prompt
    assert "never write a period that is not in a tool result" in prompt


def test_the_ratio_table_is_not_attributed_to_the_filing():
    prompt = _normalised()

    assert "do not describe the structured ratio table" in prompt
    assert 'as "from the annual report"' in prompt


def test_conflicting_sources_must_be_named_and_not_merged():
    prompt = _normalised()

    assert "name the source and period of each" in prompt
    assert "never repeat the structured figure in the same sentence" in prompt


def test_filing_questions_still_quote_the_excerpt():
    assert "quote the `search_filings` excerpts verbatim" in _normalised()


def test_filing_statements_must_carry_a_page():
    prompt = _normalised()

    assert "end each filing-derived statement with `(page n)`" in prompt
