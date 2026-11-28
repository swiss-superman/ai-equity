"""The N1 baseline must hold the company tools directly and cache one build."""

import pytest

from src.agents import single_agent


@pytest.fixture(autouse=True)
def _reset_cache():
    single_agent._agents.clear()
    yield
    single_agent._agents.clear()


def test_the_baseline_has_no_subagents_and_the_company_tools(monkeypatch):
    captured = {}

    def fake_create(**kwargs):
        captured.update(kwargs)
        return object()

    monkeypatch.setattr(single_agent, "create_deep_agent", fake_create)
    monkeypatch.setattr(
        single_agent, "_get_model_kwargs", lambda: {"model": "fake-model"}
    )
    monkeypatch.setattr(single_agent, "get_memory_config", lambda: {})

    single_agent.build_single_agent()

    assert captured["model"] == "fake-model"
    assert captured["subagents"] == []
    tool_names = {getattr(tool, "name", None) for tool in captured["tools"]}
    assert "resolve_company" in tool_names
    assert "search_filings" in tool_names
    assert "task" not in tool_names


def test_the_prompt_reuses_the_company_citation_rules(monkeypatch):
    from src.agents.prompts.company import COMPANY_ANALYSIS_PROMPT

    captured = {}
    monkeypatch.setattr(
        single_agent, "create_deep_agent", lambda **kwargs: captured.update(kwargs)
    )
    monkeypatch.setattr(single_agent, "_get_model_kwargs", lambda: {})
    monkeypatch.setattr(single_agent, "_get_model_string", lambda: "ollama:x")
    monkeypatch.setattr(single_agent, "get_memory_config", lambda: {})

    single_agent.build_single_agent()

    assert COMPANY_ANALYSIS_PROMPT in captured["system_prompt"]
    assert captured["model"] == "ollama:x"


def test_the_agent_is_built_once(monkeypatch):
    calls = []

    def fake_create(**_kwargs):
        calls.append(1)
        return object()

    monkeypatch.setattr(single_agent, "create_deep_agent", fake_create)
    monkeypatch.setattr(single_agent, "_get_model_kwargs", lambda: {})
    monkeypatch.setattr(single_agent, "_get_model_string", lambda: "ollama:x")
    monkeypatch.setattr(single_agent, "get_memory_config", lambda: {})

    first = single_agent.build_single_agent()
    second = single_agent.build_single_agent()

    assert first is second
    assert len(calls) == 1


def test_the_prompt_variants_are_cached_separately(monkeypatch):
    from src.agents.prompts.company import STRICT_ABSTENTION_LINE

    prompts = []

    def fake_create(**kwargs):
        prompts.append(kwargs["system_prompt"])
        return object()

    monkeypatch.setattr(single_agent, "create_deep_agent", fake_create)
    monkeypatch.setattr(single_agent, "_get_model_kwargs", lambda: {})
    monkeypatch.setattr(single_agent, "_get_model_string", lambda: "ollama:x")
    monkeypatch.setattr(single_agent, "get_memory_config", lambda: {})

    current = single_agent.build_single_agent("current")
    weak = single_agent.build_single_agent("weak")

    assert current is not weak
    assert len(prompts) == 2
    assert STRICT_ABSTENTION_LINE in prompts[0]
    assert STRICT_ABSTENTION_LINE not in prompts[1]


def test_the_company_prompt_strict_variant_adds_the_same_line():
    from src.agents.prompts.company import (
        COMPANY_ANALYSIS_PROMPT,
        STRICT_ABSTENTION_LINE,
        company_analysis_prompt,
    )

    assert company_analysis_prompt("current") == COMPANY_ANALYSIS_PROMPT
    assert company_analysis_prompt("weak") == COMPANY_ANALYSIS_PROMPT
    strict = company_analysis_prompt("strict")
    assert strict.startswith(COMPANY_ANALYSIS_PROMPT.rstrip())
    assert strict.rstrip().endswith(STRICT_ABSTENTION_LINE)


def test_the_default_prompts_are_byte_identical_to_the_recorded_runs():
    """Pin the prompts the paid runs were made with.

    ``m1-02`` and ``n1-02`` sent these exact strings. If either hash changes,
    the recorded runs no longer describe the code and the evidence README has
    to be updated with a new run, so the change must be deliberate.
    """
    import hashlib

    from src.agents.prompts.company import COMPANY_ANALYSIS_PROMPT
    from src.agents.single_agent import SINGLE_AGENT_PROMPT

    assert (
        hashlib.sha256(COMPANY_ANALYSIS_PROMPT.encode()).hexdigest()
        == "a262ad3f99ab204a0a6fda82181f1f2af5888b8916a5f4b5f6d2778596ea3d0d"
    )
    assert (
        hashlib.sha256(SINGLE_AGENT_PROMPT.encode()).hexdigest()
        == "de73f6bce99fa73cf3b0b27ce45ff6bce95bc878e21a756e4cc94a89cf789cac"
    )
