"""Company analysis sub-agent definition."""

from src.agents.prompts.company import company_analysis_prompt
from src.agents.tools.calculator import calculate
from src.agents.tools.financial import (
    get_latest_financials,
    calculate_ratios,
    detect_risk_flags,
)
from src.agents.tools.vector_search import search_filings
from src.agents.tools.news import get_recent_news


def get_company_subagent(prompt_variant: str = "current") -> dict:
    """Return the company-analysis sub-agent configuration.

    ``prompt_variant="strict"`` appends the strict-abstention line used by the
    abstention 2x2; the default reproduces the recorded runs.
    """
    return {
        "name": "company-analysis",
        "description": (
            "Perform a deep-dive analysis of a single company: "
            "financials, ratios, risk flags, filing search, and recent news. "
            "Use this for questions about a company's annual report, quarterly "
            "results, or any published filing — those documents are already "
            "indexed and searched by the search_filings tool. "
            "Pass the company_id (UUID string) in your task prompt."
        ),
        "system_prompt": company_analysis_prompt(prompt_variant),
        "tools": [
            get_latest_financials,
            calculate_ratios,
            detect_risk_flags,
            search_filings,
            get_recent_news,
            calculate,
        ],
    }
