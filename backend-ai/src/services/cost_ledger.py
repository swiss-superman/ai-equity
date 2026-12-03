"""Append-only cost ledger shared by indexing and experiment runs.

Every paid call is recorded as one JSON line so the total spend can be audited
after the fact. The experiment harness enforces a hard stop from this file;
indexing records its embedding spend here too, otherwise the corpus cost is
invisible to the budget.

Prices are USD per 1M tokens, from the published OpenAI price list at the time
the runs were recorded. They are configuration, not measurements: a run
manifest stores the price table it used, so a later price change does not
silently rewrite an old total.
"""

from __future__ import annotations

import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Optional

ROOT = Path(__file__).resolve().parents[3]
DEFAULT_LEDGER = ROOT / "research" / "cost_ledger.jsonl"


def _target(path: Optional[Path] = None) -> Path:
    """The ledger file: explicit path, then MINERVA_COST_LEDGER, then the default.

    A reproduction sets the environment variable so its spend is recorded
    separately and starts at zero; the recorded ledger is left untouched.
    """
    if path is not None:
        return Path(path)
    override = os.environ.get("MINERVA_COST_LEDGER")
    return Path(override) if override else DEFAULT_LEDGER


# USD per 1M tokens.
CHAT_PRICES: dict[str, dict[str, float]] = {
    "gpt-4o-mini": {"input": 0.15, "output": 0.60},
    "gpt-4o": {"input": 2.50, "output": 10.00},
}

EMBEDDING_PRICES: dict[str, float] = {
    "text-embedding-3-small": 0.02,
    "text-embedding-3-large": 0.13,
}

# Local models are genuinely zero-cost. Listing them explicitly keeps the
# ledger honest instead of treating "no price" as "free" by accident.
LOCAL_MODELS = {"nomic-embed-text", "mxbai-embed-large"}


class BudgetExceeded(RuntimeError):
    """The next run would cross the configured spend ceiling."""


def estimate_tokens(text: str) -> int:
    """Token count for embedding cost, using the model's tokenizer.

    ``cl100k_base`` is the tokenizer behind text-embedding-3-*; tiktoken is
    already a dependency. The character fallback is only for environments
    where it is unavailable.
    """
    try:
        import tiktoken

        return len(tiktoken.get_encoding("cl100k_base").encode(text))
    except Exception:
        return max(1, len(text) // 4)


def estimate_embedding_tokens(texts: Iterable[str]) -> int:
    return sum(estimate_tokens(text) for text in texts)


DATED_MODEL = re.compile(r"-\d{4}-\d{2}-\d{2}$")


def _price_key(model: str) -> str:
    """The price-table key for a dated snapshot alias.

    OpenAI returns ``gpt-4o-mini-2024-07-18``; the price table lists
    ``gpt-4o-mini``. A dated snapshot is the same price as its family, and
    treating an unknown alias as free would make the ledger understate spend.
    """
    return DATED_MODEL.sub("", model)


def chat_cost(model: str, input_tokens: int, output_tokens: int) -> float:
    price = CHAT_PRICES.get(model) or CHAT_PRICES.get(_price_key(model))
    if price is None:
        raise KeyError(
            f"no price for chat model {model!r}; add it to CHAT_PRICES before "
            "recording a run so the ledger total stays real"
        )
    return (
        input_tokens * price["input"] + output_tokens * price["output"]
    ) / 1_000_000


def embedding_cost(model: str, tokens: int) -> float:
    if model in LOCAL_MODELS:
        return 0.0
    price = EMBEDDING_PRICES.get(model) or EMBEDDING_PRICES.get(_price_key(model))
    if price is None:
        raise KeyError(
            f"no price for embedding model {model!r}; add it to "
            "EMBEDDING_PRICES before recording a run"
        )
    return tokens * price / 1_000_000


def append(entry: dict[str, Any], path: Optional[Path] = None) -> dict[str, Any]:
    """Append one record and return it with a UTC timestamp."""
    target = _target(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    record = {"at": datetime.now(timezone.utc).isoformat(), **entry}
    with target.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, sort_keys=True) + "\n")
    return record


def read(path: Optional[Path] = None) -> list[dict[str, Any]]:
    target = _target(path)
    if not target.exists():
        return []
    entries = []
    with target.open("r", encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if line:
                entries.append(json.loads(line))
    return entries


def total(path: Optional[Path] = None) -> dict[str, Any]:
    """Total spend, split by kind, with a per-model breakdown."""
    entries = read(path)
    by_kind: dict[str, float] = {}
    by_model: dict[str, float] = {}
    for entry in entries:
        usd = float(entry.get("usd") or 0.0)
        kind = entry.get("kind") or "unknown"
        by_kind[kind] = by_kind.get(kind, 0.0) + usd
        model = entry.get("model") or "unknown"
        by_model[model] = by_model.get(model, 0.0) + usd
    return {
        "entries": len(entries),
        "usd": sum(float(entry.get("usd") or 0.0) for entry in entries),
        "by_kind": by_kind,
        "by_model": by_model,
    }


def check_budget(
    limit_usd: float,
    next_usd: float = 0.0,
    path: Optional[Path] = None,
) -> dict[str, Any]:
    """Raise if ``spent + next_usd`` would cross ``limit_usd``."""
    spent = total(path)["usd"]
    projected = spent + next_usd
    if projected > limit_usd:
        raise BudgetExceeded(
            f"ledger ${spent:.2f} + next ${next_usd:.2f} = ${projected:.2f} "
            f"exceeds the ${limit_usd:.2f} ceiling"
        )
    return {"spent": spent, "projected": projected, "limit": limit_usd}
