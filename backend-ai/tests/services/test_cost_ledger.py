"""Cost ledger: every recorded dollar must come from a published price."""

import pytest

from src.services import cost_ledger as ledger


def test_chat_cost_uses_per_million_prices():
    assert ledger.chat_cost("gpt-4o-mini", 1_000_000, 0) == pytest.approx(0.15)
    assert ledger.chat_cost("gpt-4o-mini", 0, 1_000_000) == pytest.approx(0.60)


def test_chat_cost_mixes_input_and_output():
    assert ledger.chat_cost("gpt-4o-mini", 100_000, 50_000) == pytest.approx(
        0.015 + 0.030
    )


def test_a_dated_snapshot_uses_its_family_price():
    assert ledger.chat_cost(
        "gpt-4o-mini-2024-07-18", 1_000_000, 0
    ) == pytest.approx(0.15)


def test_an_unpriced_chat_model_raises():
    with pytest.raises(KeyError, match="no price for chat model"):
        ledger.chat_cost("some-new-model", 10, 10)


def test_openai_embedding_cost_is_per_million_tokens():
    assert ledger.embedding_cost(
        "text-embedding-3-small", 1_000_000
    ) == pytest.approx(0.02)


def test_local_embeddings_are_zero_cost():
    assert ledger.embedding_cost("nomic-embed-text", 9_000_000) == 0.0


def test_an_unpriced_embedding_model_raises():
    with pytest.raises(KeyError, match="no price for embedding model"):
        ledger.embedding_cost("mystery-embed", 1000)


def test_estimate_tokens_counts_text():
    assert ledger.estimate_tokens("revenue growth") >= 2


def test_estimate_embedding_tokens_sums_the_chunks():
    texts = ["one two three", "four five six"]

    assert ledger.estimate_embedding_tokens(texts) >= 6


def test_append_read_and_total(tmp_path):
    path = tmp_path / "ledger.jsonl"

    ledger.append({"kind": "chat", "model": "gpt-4o-mini", "usd": 0.25}, path)
    ledger.append({"kind": "embedding", "model": "text-embedding-3-small", "usd": 0.05}, path)

    assert len(ledger.read(path)) == 2
    totals = ledger.total(path)
    assert totals["usd"] == pytest.approx(0.30)
    assert totals["by_kind"]["chat"] == pytest.approx(0.25)
    assert totals["by_model"]["text-embedding-3-small"] == pytest.approx(0.05)


def test_missing_ledger_reads_as_empty(tmp_path):
    totals = ledger.total(tmp_path / "absent.jsonl")

    assert totals == {"entries": 0, "usd": 0.0, "by_kind": {}, "by_model": {}}


def test_env_var_redirects_the_default_ledger(tmp_path, monkeypatch):
    path = tmp_path / "cost_ledger.repro.jsonl"
    monkeypatch.setenv("MINERVA_COST_LEDGER", str(path))

    ledger.append({"kind": "chat", "model": "gpt-4o-mini", "usd": 0.1})

    assert path.exists()
    assert ledger.total()["entries"] == 1


def test_check_budget_allows_a_run_under_the_ceiling(tmp_path):
    path = tmp_path / "ledger.jsonl"
    ledger.append({"kind": "chat", "usd": 1.0}, path)

    status = ledger.check_budget(2.50, next_usd=0.5, path=path)

    assert status["projected"] == pytest.approx(1.5)


def test_check_budget_stops_before_crossing(tmp_path):
    path = tmp_path / "ledger.jsonl"
    ledger.append({"kind": "chat", "usd": 2.4}, path)

    with pytest.raises(ledger.BudgetExceeded):
        ledger.check_budget(2.50, next_usd=0.2, path=path)
