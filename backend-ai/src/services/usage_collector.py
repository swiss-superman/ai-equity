"""Per-request LLM token accounting.

The chat response used to report only the last message's ``token_usage``. That
is the orchestrator's final call; the sub-agents do the expensive work and the
orchestrator never sees their usage. A 4-call turn was recorded as one call.

LangGraph forwards the parent's callbacks to sub-agents (deepagents relies on
this for tracing), so a callback passed in the agent config sees every model
call in the turn. Records are collected in a ``ContextVar``, the same
request-scoped pattern as ``citation_collector``.
"""

from __future__ import annotations

import time
from contextvars import ContextVar, Token
from typing import Any, Iterable, Optional

from langchain_core.callbacks import BaseCallbackHandler

_records: ContextVar[Optional[list[dict[str, Any]]]] = ContextVar(
    "usage_collector", default=None
)


def start_collection() -> Token:
    """Begin collecting usage for the current request context."""
    return _records.set([])


def stop_collection(token: Token) -> list[dict[str, Any]]:
    """End collection and return every call recorded since the start."""
    collected = list(_records.get() or [])
    _records.reset(token)
    return collected


def collecting() -> bool:
    return _records.get() is not None


def reset() -> None:
    """Drop any collection in the current context (tests, script cleanup)."""
    _records.set(None)


def record(usage: dict[str, Any]) -> None:
    """Append one model call. No-op outside a collection."""
    bucket = _records.get()
    if bucket is None:
        return
    bucket.append(usage)


def summarise(records: Iterable[dict[str, Any]]) -> dict[str, Any]:
    """Totals for a turn, plus the individual calls for the run manifest."""
    calls = list(records)
    return {
        "llm_calls": len(calls),
        "input_tokens": sum(int(call.get("input_tokens") or 0) for call in calls),
        "output_tokens": sum(int(call.get("output_tokens") or 0) for call in calls),
        "total_tokens": sum(int(call.get("total_tokens") or 0) for call in calls),
        "models": sorted({call["model"] for call in calls if call.get("model")}),
        "calls": calls,
    }


def _from_llm_output(response: Any) -> Optional[dict[str, Any]]:
    llm_output = getattr(response, "llm_output", None) or {}
    usage = llm_output.get("token_usage") or llm_output.get("usage") or {}
    if not usage:
        return None

    input_tokens = usage.get("prompt_tokens") or usage.get("input_tokens") or 0
    output_tokens = (
        usage.get("completion_tokens") or usage.get("output_tokens") or 0
    )
    total_tokens = usage.get("total_tokens") or (input_tokens + output_tokens)
    if not total_tokens:
        return None
    return {
        "model": llm_output.get("model_name") or llm_output.get("model"),
        "input_tokens": int(input_tokens),
        "output_tokens": int(output_tokens),
        "total_tokens": int(total_tokens),
    }


def _from_generations(response: Any) -> Optional[dict[str, Any]]:
    """Fallback for providers that report usage on the message, not llm_output."""
    for generation_list in getattr(response, "generations", None) or []:
        for generation in generation_list:
            message = getattr(generation, "message", None)
            if message is None:
                continue
            metadata = getattr(message, "usage_metadata", None) or {}
            response_metadata = getattr(message, "response_metadata", None) or {}
            usage = metadata or response_metadata.get("token_usage") or {}
            if not usage:
                continue
            input_tokens = usage.get("input_tokens") or usage.get(
                "prompt_tokens"
            ) or 0
            output_tokens = usage.get("output_tokens") or usage.get(
                "completion_tokens"
            ) or 0
            total_tokens = usage.get("total_tokens") or (input_tokens + output_tokens)
            if not total_tokens:
                continue
            return {
                "model": response_metadata.get("model_name")
                or response_metadata.get("model"),
                "input_tokens": int(input_tokens),
                "output_tokens": int(output_tokens),
                "total_tokens": int(total_tokens),
            }
    return None


class UsageCallbackHandler(BaseCallbackHandler):
    """Record one entry per model call, including sub-agent calls.

    Instantiate per request: ``_starts`` is the only mutable state and it is
    keyed by LangChain's run id, so concurrent turns cannot interfere.
    """

    def __init__(self) -> None:
        self._starts: dict[str, float] = {}

    def on_chat_model_start(self, _serialized, _messages, *, run_id, **_kwargs):
        self._starts[str(run_id)] = time.monotonic()

    def on_llm_start(self, _serialized, _prompts, *, run_id, **_kwargs):
        # Some providers emit on_llm_start instead of on_chat_model_start.
        self._starts.setdefault(str(run_id), time.monotonic())

    def on_llm_end(self, response, *, run_id, **_kwargs):
        started = self._starts.pop(str(run_id), None)
        usage = _from_llm_output(response) or _from_generations(response)
        if usage is None:
            return
        if started is not None:
            usage["latency_ms"] = int((time.monotonic() - started) * 1000)
        record(usage)
