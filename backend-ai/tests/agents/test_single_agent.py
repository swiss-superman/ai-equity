"""The N1 baseline must hold the company tools directly and cache one build."""

import pytest

from src.agents import single_agent


@pytest.fixture(autouse=True)
def _reset_cache():
    single_agent._agent = None
    yield
    single_agent._agent = None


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
