"""Per-request collection of retrieval hits, for structured citations.

Why this exists: the orchestrator never sees the sub-agent's tool results. The
parent graph only receives the text the ``task`` tool returns, so walking
``result["messages"]`` cannot recover which filing chunks a turn actually used.

So the sources are recorded where they are produced — in the retrieval tools —
and read back by the chat service after the agent returns.

Scope: a ``ContextVar``. FastAPI runs each sync request in one worker thread,
and LangGraph executes tools in the caller's context, including tools inside
``create_deep_agent`` sub-agents (verified with a scripted model). Concurrent
requests therefore cannot see each other's sources.
"""

from __future__ import annotations

import hashlib
from contextvars import ContextVar, Token
from typing import Any, Iterable, Optional

MAX_SOURCES = 20
SNIPPET_CHARS = 400

_collector: ContextVar[Optional[list[dict[str, Any]]]] = ContextVar(
    "citation_collector", default=None
)


def start_collection() -> Token:
    """Begin collecting for the current request context."""
    return _collector.set([])


def stop_collection(token: Token) -> list[dict[str, Any]]:
    """End collection and return everything recorded since ``start_collection``."""
    collected = list(_collector.get() or [])
    _collector.reset(token)
    return collected


def collecting() -> bool:
    return _collector.get() is not None


def reset() -> None:
    """Drop any collection in the current context (tests, script cleanup)."""
    _collector.set(None)


def _fingerprint(source: dict[str, Any]) -> str:
    key = "|".join(
        str(source.get(field) or "")
        for field in ("type", "filing_id", "page_number", "section", "text")
    )
    return hashlib.sha1(key.encode("utf-8")).hexdigest()[:16]


def _normalise(hit: dict[str, Any], kind: str) -> dict[str, Any]:
    text = hit.get("text") or ""
    return {
        "type": kind,
        "text": text[:SNIPPET_CHARS],
        "score": hit.get("score"),
        "company": hit.get("company"),
        "filing_id": hit.get("filing_id"),
        "filing_type": hit.get("filing_type"),
        "filing_date": hit.get("filing_date"),
        "section": hit.get("section"),
        "page_number": hit.get("page_number"),
        "page_end": hit.get("page_end"),
        "slide_title": hit.get("slide_title"),
    }


def record(hits: Iterable[dict[str, Any]], kind: str) -> list[dict[str, Any]]:
    """Record retrieval hits for the current request, ignoring duplicates.

    No-op outside a collection, so direct tool use and scripts are unaffected.
    Error entries (``{"error": ...}``) are not citations.
    """
    bucket = _collector.get()
    if bucket is None:
        return []

    added: list[dict[str, Any]] = []
    for hit in hits or []:
        if not isinstance(hit, dict) or hit.get("error"):
            continue
        source = _normalise(hit, kind)
        fingerprint = _fingerprint(source)
        if any(existing.get("id") == fingerprint for existing in bucket):
            continue
        source["id"] = fingerprint
        bucket.append(source)
        added.append(source)
        if len(bucket) >= MAX_SOURCES:
            break
    return added
