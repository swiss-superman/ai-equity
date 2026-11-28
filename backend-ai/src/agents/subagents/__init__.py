"""Sub-agent definitions for the orchestrator."""

from src.agents.subagents.company import get_company_subagent
from src.agents.subagents.comparison import get_comparison_subagent
from src.agents.subagents.portfolio import get_portfolio_subagent
from src.agents.subagents.news import get_news_subagent
from src.agents.subagents.doc_insight import get_doc_insight_subagent
from src.agents.subagents.thematic import get_thematic_subagent


def get_all_subagents(
    include_doc_insight: bool = True, prompt_variant: str = "current"
) -> list[dict]:
    """Return the sub-agent config dicts for ``create_deep_agent``.

    ``doc-insight`` is only useful when a document is actually in scope (an
    ``upload_id``, a file path, or a URL). Mounting it unconditionally let the
    orchestrator route "the latest annual report" to it, where it had nothing
    to read and replied "please upload the document" instead of searching the
    indexed filings. The default keeps the previous full set.

    ``prompt_variant="strict"`` applies the strict-abstention line to the
    company sub-agent; the default reproduces the recorded runs.
    """
    specs = [
        get_company_subagent(prompt_variant),
        get_comparison_subagent(),
        get_portfolio_subagent(),
        get_news_subagent(),
    ]
    if include_doc_insight:
        specs.append(get_doc_insight_subagent())
    specs.append(get_thematic_subagent())
    return specs


__all__ = ["get_all_subagents"]
