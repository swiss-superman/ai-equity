"""Routing must separate indexed filings from uploaded documents.

Observed failure: "What was Reliance Industries' revenue growth in the latest
annual report?" was delegated to ``doc-insight``, which has nothing to read
without an upload and replied "please upload the document". The filings were
already indexed and ``company-analysis`` could have retrieved them.
"""

from src.agents.prompts.orchestrator import ORCHESTRATOR_PROMPT
from src.agents.subagents import get_all_subagents


def _subagent(name):
    return next(spec for spec in get_all_subagents() if spec["name"] == name)


def test_orchestrator_prompt_marks_filings_as_indexed():
    lowered = ORCHESTRATOR_PROMPT.lower()

    assert "already" in lowered and "indexed" in lowered
    assert "upload_id=none" in ORCHESTRATOR_PROMPT
    assert "never ask the user to upload" in lowered


def test_company_analysis_owns_filing_questions():
    description = _subagent("company-analysis")["description"].lower()

    assert "annual report" in description
    assert "already indexed" in description


def test_doc_insight_excludes_published_filings():
    description = _subagent("doc-insight")["description"].lower()

    assert "do not use" in description
    assert "published filings" in description


def test_doc_insight_does_not_advertise_itself_by_document_type():
    description = _subagent("doc-insight")["description"].lower()

    # "annual report" used to appear in the description's first sentence, which
    # is what pulled the router towards doc-insight for a company filing
    # question. It may still appear in the explicit exclusion clause.
    advertised = description.split("do not use")[0]

    assert "annual report" not in advertised
