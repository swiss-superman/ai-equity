"""Provider wiring for the orchestrator.

The orchestrator used to pass hosted models as ``provider:model`` strings,
which works only when the key happens to be in ``os.environ``. OpenAI now gets
an explicit ``ChatOpenAI`` built from settings, like DeepSeek and Groq.
"""

import pytest

from src.agents import orchestrator
from src.config import get_settings


@pytest.fixture(autouse=True)
def _clear_agent_cache():
    orchestrator._agents.clear()
    yield
    orchestrator._agents.clear()


@pytest.fixture
def openai_settings(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "llm_provider", "openai", raising=False)
    monkeypatch.setattr(settings, "llm_model", "gpt-4o-mini", raising=False)
    monkeypatch.setattr(settings, "openai_api_key", "sk-test-not-real", raising=False)
    return settings


def test_model_string_uses_the_openai_prefix(openai_settings):
    assert orchestrator._get_model_string() == "openai:gpt-4o-mini"


def test_openai_provider_builds_a_chat_model_from_settings(openai_settings):
    model = orchestrator._get_model_kwargs()["model"]

    assert type(model).__name__ == "ChatOpenAI"
    assert model.model_name == "gpt-4o-mini"


def test_agent_builds_with_the_openai_provider(openai_settings):
    agent = orchestrator.build_research_agent()

    assert type(agent).__name__ == "CompiledStateGraph"


def test_ollama_provider_keeps_the_string_path(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "llm_provider", "ollama", raising=False)
    monkeypatch.setattr(settings, "llm_model", "qwen2.5:7b-instruct", raising=False)

    assert "model" not in orchestrator._get_model_kwargs()
    assert orchestrator._get_model_string() == "ollama:qwen2.5:7b-instruct"
