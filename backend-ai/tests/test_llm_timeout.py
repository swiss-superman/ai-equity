"""The Ollama client needs a finite timeout and the agent a step cap.

Both were unbounded/opaque before: ``ollama.Client`` defaults to ``timeout=None``
(so one stalled generation hangs a worker forever), and ``agent.invoke`` relied
on LangGraph's implicit default recursion limit of 25.
"""

import pytest

from src.config import get_settings
from src.llm import get_llm


@pytest.fixture
def ollama_settings(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "llm_provider", "ollama", raising=False)
    monkeypatch.setattr(settings, "ollama_timeout", 123.0, raising=False)
    return settings


def test_ollama_timeout_is_positive():
    assert get_settings().ollama_timeout > 0


def test_agent_recursion_limit_is_positive():
    assert get_settings().agent_recursion_limit > 0


def test_ollama_client_receives_the_configured_timeout(ollama_settings):
    llm = get_llm()

    assert llm.client_kwargs["timeout"] == 123.0
    assert llm.async_client_kwargs["timeout"] == 123.0
