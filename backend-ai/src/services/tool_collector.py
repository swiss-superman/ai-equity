"""Per-request tool-call accounting.

The benchmark needs to know which sub-agent a turn routed to and which tools it
called. Neither is visible in the final message: the orchestrator's ``task``
call and every sub-agent tool run inside the graph.

Like ``usage_collector``, records live in a ``ContextVar`` and a LangChain
callback is attached to the turn config, so sub-agent tools are included.
Arguments are sanitised and truncated — a tool input can contain a whole
document, and the run record is not a place to copy it.
"""

from __future__ import annotations

from contextvars import ContextVar, Token
from typing import Any, Optional

from langchain_core.callbacks import BaseCallbackHandler

_records: ContextVar[Optional[list[dict[str, Any]]]] = ContextVar(
    "tool_collector", default=None
)

TASK_TOOL_NAMES = {"task", "task_tool"}


def start_collection() -> Token:
    return _records.set([])


def stop_collection(token: Token) -> list[dict[str, Any]]:
    collected = list(_records.get() or [])
    _records.reset(token)
    return collected


def collecting() -> bool:
    return _records.get() is not None


def reset() -> None:
    _records.set(None)


def record(name: str, args: Any = None) -> None:
    bucket = _records.get()
    if bucket is None:
        return
    bucket.append({"name": name, "args": _sanitise(args)})


def _sanitise(value: Any, depth: int = 0) -> Any:
    if depth > 2:
        return "…"
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, str):
        return value if len(value) <= 500 else value[:500] + "…"
    if isinstance(value, dict):
        return {
            str(key): _sanitise(item, depth + 1)
            for key, item in list(value.items())[:20]
        }
    if isinstance(value, (list, tuple, set)):
        return [_sanitise(item, depth + 1) for item in list(value)[:10]]
    return str(value)[:200]


def route_from(records: list[dict[str, Any]]) -> str:
    """The first sub-agent the orchestrator delegated to, else ``direct``."""
    for record_ in records:
        if record_.get("name") in TASK_TOOL_NAMES:
            args = record_.get("args") or {}
            if isinstance(args, dict):
                subagent = args.get("subagent_type") or args.get("subagent")
                if subagent:
                    return str(subagent)
            return "task"
    return "direct"


class ToolCallbackHandler(BaseCallbackHandler):
    """Record tool starts; one handler per turn."""

    def on_tool_start(
        self,
        serialized: Optional[dict[str, Any]] = None,
        input_str: Optional[str] = None,
        *,
        inputs: Optional[dict[str, Any]] = None,
        run_id: Any = None,
        **_kwargs: Any,
    ) -> None:
        name = (serialized or {}).get("name") or "tool"
        payload = inputs if inputs is not None else input_str
        record(str(name), payload)

    def on_tool_error(self, error: BaseException, *, run_id: Any = None, **_kwargs: Any) -> None:
        record("tool_error", {"error": f"{type(error).__name__}: {error}"})
