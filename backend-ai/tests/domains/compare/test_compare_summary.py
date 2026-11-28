"""The comparison summary must follow ``LLM_PROVIDER``.

It used to build ``ChatOllama`` directly. With ``LLM_PROVIDER=openai`` the
endpoint still blocked on a local Ollama model until ``ollama_timeout``, then
fell back — and the three compare integration tests spent 171-216 s each doing
it. That is 571 s of a 575 s suite.
"""

import pytest

from src.domains.compare.service import CompareService

COMPANY_A = {"company_name": "Alpha Industries", "ticker_nse": "ALPHA"}
COMPANY_B = {"company_name": "Beta Manufacturing", "ticker_nse": "BETA"}
COMPARISON = {
    "growth": "A",
    "profitability": "A",
    "risk": "B",
    "valuation": "A",
}
DETAILED = {"full_report": "Growth: Alpha 20.0 vs Beta 9.0."}


def _service():
    # Bypass __init__: it builds a FinancialService and a Gemini client, and
    # this method only needs the object.
    return CompareService.__new__(CompareService)


def test_the_summary_uses_the_configured_llm(monkeypatch):
    seen = {}

    class _LLM:
        def invoke(self, prompt):
            seen["prompt"] = prompt
            return type("Response", (), {"content": "  Alpha Industries wins.  "})()

    def _get_llm(**kwargs):
        seen["kwargs"] = kwargs
        return _LLM()

    monkeypatch.setattr("src.llm.get_llm", _get_llm)

    summary = _service()._generate_local_summary(
        COMPANY_A, COMPANY_B, COMPARISON, DETAILED
    )

    assert summary == "Alpha Industries wins."
    assert seen["kwargs"] == {"temperature": 0.2}
    assert "Alpha Industries" in seen["prompt"]
    assert "Beta Manufacturing" in seen["prompt"]


def test_a_provider_failure_returns_the_deterministic_summary(monkeypatch):
    def _broken(**_kwargs):
        raise RuntimeError("no provider configured")

    monkeypatch.setattr("src.llm.get_llm", _broken)

    summary = _service()._generate_local_summary(
        COMPANY_A, COMPANY_B, COMPARISON, DETAILED
    )

    assert "Alpha Industries vs Beta Manufacturing" in summary
    assert "growth winner=A" in summary
    assert "risk winner=B" in summary


def test_empty_model_output_returns_the_deterministic_summary(monkeypatch):
    class _Empty:
        def invoke(self, _prompt):
            return type("Response", (), {"content": "   "})()

    monkeypatch.setattr("src.llm.get_llm", lambda **_kwargs: _Empty())

    summary = _service()._generate_local_summary(
        COMPANY_A, COMPANY_B, COMPARISON, DETAILED
    )

    assert "growth winner=A" in summary
