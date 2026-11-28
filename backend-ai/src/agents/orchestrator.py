"""Orchestrator: builds the main deep agent with sub-agents, skills, and
long-term memory for equity research."""

from __future__ import annotations

import logging
from typing import Any

from deepagents import create_deep_agent

from src.agents.memory import get_memory_config
from src.agents.prompts.orchestrator import ORCHESTRATOR_PROMPT
from src.agents.subagents import get_all_subagents
from src.agents.tools.company_resolver import resolve_company
from src.agents.tools.web_search import internet_search
from src.config import get_settings

logger = logging.getLogger(__name__)

_agents: dict[tuple[bool, str], Any] = {}


def _get_model_string() -> str:
    """Map ``src.config`` settings to the ``provider:model`` format expected by
    ``create_deep_agent``."""
    s = get_settings()
    model = s.get_llm_model()

    if s.llm_provider == "ollama":
        return f"ollama:{model}"
    if s.llm_provider == "openai":
        return f"openai:{model}"
    if s.llm_provider == "groq":
        return f"openai:{model}"
    if s.llm_provider == "deepseek":
        return f"openai:{model}"
    return f"ollama:{model}"


def _get_model_kwargs() -> dict[str, Any]:
    """Return extra keyword arguments needed for providers that require custom
    base URLs or API keys (Groq, DeepSeek) beyond what the ``provider:model``
    string provides."""
    s = get_settings()
    kwargs: dict[str, Any] = {}

    if s.llm_provider == "groq":
        from src.agents.middleware_groq import GroqChatOpenAI

        kwargs["model"] = GroqChatOpenAI(
            model=s.get_llm_model(),
            api_key=s.groq_api_key or "",
            base_url=s.groq_base_url,
            temperature=s.llm_temperature,
            # Report usage on every call, including streamed ones; the
            # benchmark's token accounting depends on it.
            stream_usage=True,
        )
    elif s.llm_provider == "openai":
        from langchain_openai import ChatOpenAI

        kwargs["model"] = ChatOpenAI(
            model=s.get_llm_model(),
            api_key=s.openai_api_key or "",
            temperature=s.llm_temperature,
            stream_usage=True,
        )
    elif s.llm_provider == "deepseek":
        from src.agents.middleware_openai_compat import StrictOpenAICompatChatOpenAI

        kwargs["model"] = StrictOpenAICompatChatOpenAI(
            model=s.get_llm_model(),
            api_key=s.deepseek_api_key or "",
            base_url=s.deepseek_base_url,
            temperature=s.llm_temperature,
            stream_usage=True,
        )

    return kwargs


def build_research_agent(
    include_doc_insight: bool = True, prompt_variant: str = "current"
):
    """Build and return the compiled orchestrator deep agent.

    The orchestrator has two lightweight tools (``resolve_company`` and
    ``internet_search``), delegates heavy analysis to specialist sub-agents,
    and is equipped with:
    - **Long-term memory** via CompositeBackend (/memories/ persists across sessions)
    - **Skills** (progressive disclosure) for Indian equity, annual-report,
      and portfolio-strategy domain knowledge
    - **Checkpointer** for conversation continuity within a session

    ``include_doc_insight=False`` omits the document sub-agent, which cannot do
    anything without an uploaded document in scope. ``prompt_variant="strict"``
    applies the strict-abstention line to the company sub-agent. Each
    (doc_insight, variant) pair is cached separately.
    """
    key = (include_doc_insight, prompt_variant)
    cached = _agents.get(key)
    if cached is not None:
        return cached

    extra = _get_model_kwargs()

    if "model" in extra:
        model = extra.pop("model")
    else:
        model = _get_model_string()

    memory_cfg = get_memory_config()

    agent = create_deep_agent(
        model=model,
        tools=[resolve_company, internet_search],
        system_prompt=ORCHESTRATOR_PROMPT,
        subagents=get_all_subagents(
            include_doc_insight=include_doc_insight,
            prompt_variant=prompt_variant,
        ),
        **memory_cfg,
    )

    _agents[key] = agent

    logger.info(
        "Research orchestrator built (model=%s, doc_insight=%s, variant=%s, "
        "skills=%s, memory=on)",
        model,
        include_doc_insight,
        prompt_variant,
        memory_cfg.get("skills"),
    )
    return agent
