"""Test bootstrap.

Keeps the suite offline: tests must not depend on Postgres, Qdrant, or a live
LLM/embedding provider. Individual tests override APP_ENV when they need to
exercise experiment-mode behaviour.
"""

import os

os.environ.setdefault("APP_ENV", "test")
os.environ.setdefault("LLM_PROVIDER", "ollama")
os.environ.setdefault("EMBEDDING_PROVIDER", "ollama")

import pytest

from src.config import get_settings

# These are runnable scripts, not pytest modules: they execute the whole stack
# at import time and need live Postgres/Qdrant/Ollama. Run them with
# ``python test_e2e_full_flow.py``; collecting them would abort the suite.
collect_ignore = [
    "test_e2e_full_flow.py",
    "test_etl_pipeline.py",
    "test_rag_pipeline.py",
]


@pytest.fixture(autouse=True)
def _reset_settings_cache():
    """Drop the cached Settings after each test so env overrides do not leak."""
    yield
    get_settings.cache_clear()
