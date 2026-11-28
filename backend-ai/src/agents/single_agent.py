"""Single-agent baseline for the N1 ablation.

The multi-agent system routes a question to a specialist sub-agent through the
``task`` tool. This baseline removes that layer: one agent holds the company
tools directly and answers in one loop. Model, tools, corpus and grading are
identical, so the comparison isolates the orchestration.

The prompt reuses ``COMPANY_ANALYSIS_PROMPT`` verbatim for the analysis and
citation rules; only the routing instructions differ.
"""

from __future__ import annotations

import logging
from typing import Any

from deepagents import create_deep_agent

from src.agents.memory import get_memory_config
from src.agents.orchestrator import _get_model_kwargs, _get_model_string
from src.agents.prompts.company import COMPANY_ANALYSIS_PROMPT
from src.agents.tools.calculator import calculate
from src.agents.tools.company_resolver import resolve_company
from src.agents.tools.financial import (
    calculate_ratios,
    detect_risk_flags,
    get_latest_financials,
)
from src.agents.tools.news import get_recent_news
from src.agents.tools.vector_search import search_filings

logger = logging.getLogger(__name__)

SINGLE_AGENT_PROMPT = """\
You are Iris, an AI equity research assistant specialising in Indian stocks \
(NSE/BSE). You answer directly, using tools; you have no sub-agents to delegate to.

Workflow:
1. Identify the company named in the question.
2. Call `resolve_company` to convert its name or ticker into a UUID.
3. Call the tools you need, passing that UUID:
   - `search_filings` for annual reports, quarterly results and other filings.
   - `get_latest_financials`, `calculate_ratios`, `detect_risk_flags` for
     structured data.
   - `get_recent_news` for headlines.
   - `calculate` for every growth rate or percentage derived from tool values.
4. Answer only from tool results.

If the question is about a filing, `search_filings` is the authoritative source.
If it returns nothing, say so; do not answer from memory.

""" + COMPANY_ANALYSIS_PROMPT

_agent: Any = None


def build_single_agent() -> Any:
    """Build and return the single-agent baseline (cached)."""
    global _agent
    if _agent is not None:
        return _agent

    extra = _get_model_kwargs()
    model = extra.pop("model", None) or _get_model_string()

    agent = create_deep_agent(
        model=model,
        tools=[
            resolve_company,
            search_filings,
            get_latest_financials,
            calculate_ratios,
            detect_risk_flags,
            get_recent_news,
            calculate,
        ],
        system_prompt=SINGLE_AGENT_PROMPT,
        subagents=[],
        **get_memory_config(),
    )

    _agent = agent
    logger.info("Single-agent baseline built (model=%s)", model)
    return agent
