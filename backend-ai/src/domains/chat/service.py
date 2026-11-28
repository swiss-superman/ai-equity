"""Business logic for chat query and session listing."""

import logging
import time
from typing import Any, Optional
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy.orm import Session

from src.agents import build_research_agent
from src.config import get_settings
from src.db.models import ChatMessage, ChatSession, User
from src.domains.chat.citations import ensure_page_citations
from src.services.citation_collector import start_collection, stop_collection
from src.services.tool_collector import (
    ToolCallbackHandler,
    route_from,
    start_collection as start_tool_collection,
    stop_collection as stop_tool_collection,
)
from src.services.usage_collector import (
    UsageCallbackHandler,
    start_collection as start_usage_collection,
    stop_collection as stop_usage_collection,
    summarise as summarise_usage,
)
from src.utils.data_sources import DataSource

logger = logging.getLogger(__name__)

MAX_AGENT_RETRIES = 2
RETRY_BACKOFF_SECONDS = 1.0

# Extensions and schemes that mean a concrete document is in scope.
DOCUMENT_MARKERS = (
    "http://",
    "https://",
    ".pdf",
    ".pptx",
    ".ppt",
    ".docx",
    ".xlsx",
    ".txt",
)


def _document_in_scope(query: str, upload_id: Optional[UUID]) -> bool:
    """True when the document sub-agent could actually read something.

    ``doc-insight`` has no content without an upload, a path, or a URL. Mounting
    it for a plain "what did the annual report say" question let the
    orchestrator route there, where it could only answer "please upload the
    document" instead of searching the indexed filings.
    """
    if upload_id is not None:
        return True
    lowered = query.lower()
    return any(marker in lowered for marker in DOCUMENT_MARKERS)


def _agent_config(
    session_id: UUID, callbacks: Optional[list[Any]] = None
) -> dict[str, Any]:
    """LangGraph config for one chat turn.

    ``recursion_limit`` bounds the routing loop: a local model that keeps
    delegating should fail with a clear recursion error instead of running
    until the HTTP client gives up.

    ``callbacks`` reach sub-agents too — LangGraph seeds each child run from
    the parent config — so the usage handler sees every model call in the turn.
    """
    config: dict[str, Any] = {
        "configurable": {"thread_id": str(session_id)},
        "recursion_limit": get_settings().agent_recursion_limit,
    }
    if callbacks:
        config["callbacks"] = callbacks
    return config


class ChatService:
    """Encapsulates chat orchestration and persistence logic."""

    def __init__(self, db: Session):
        self.db = db

    @staticmethod
    def _build_user_message(
        query: str,
        user_id: UUID,
        expertise_level: str,
        upload_id: Optional[UUID],
    ) -> str:
        """Attach machine-readable context to the user turn.

        ``upload_id`` is always present, as ``none`` when there is no upload.
        The orchestrator prompt uses it to decide whether ``doc-insight`` is
        even applicable; leaving the key out made the model infer intent from
        the wording alone, and it routed "the annual report" to doc-insight
        instead of the indexed-filings sub-agent.
        """
        parts = [query]
        context_lines = [
            f"user_id={user_id}",
            f"upload_id={upload_id if upload_id else 'none'}",
            f"expertise_level={expertise_level}",
        ]
        parts.append(f"\n\n[Context: {', '.join(context_lines)}]")
        return "".join(parts)

    def process_query(
        self,
        user_id: UUID,
        query: str,
        expertise_level: str,
        session_id: Optional[UUID],
        upload_id: Optional[UUID],
        agent_kind: str = "multi",
        prompt_variant: str = "current",
    ) -> dict[str, Any]:
        user = self.db.query(User).filter(User.id == user_id).first()
        if not user:
            user = User(
                id=user_id,
                email=f"{user_id}@auto.equityai.dev",
                expertise_level=expertise_level,
            )
            self.db.add(user)
            self.db.flush()

        resolved_session_id = session_id
        if not resolved_session_id:
            session = ChatSession(
                user_id=user_id,
                title=query[:50],
                context_type="general",
            )
            self.db.add(session)
            self.db.commit()
            self.db.refresh(session)
            resolved_session_id = session.id
        else:
            session = (
                self.db.query(ChatSession)
                .filter(
                    ChatSession.id == resolved_session_id,
                    ChatSession.user_id == user_id,
                )
                .first()
            )
            if not session:
                raise HTTPException(status_code=404, detail="Session not found")

        if agent_kind == "single":
            from src.agents.single_agent import build_single_agent

            agent = build_single_agent(prompt_variant)
        else:
            agent = build_research_agent(
                include_doc_insight=_document_in_scope(query, upload_id),
                prompt_variant=prompt_variant,
            )
        user_message = self._build_user_message(
            query=query,
            user_id=user_id,
            expertise_level=expertise_level,
            upload_id=upload_id,
        )

        result: Optional[dict[str, Any]] = None
        last_err = None
        citation_token = start_collection()
        usage_token = start_usage_collection()
        tool_token = start_tool_collection()
        config = _agent_config(
            resolved_session_id,
            callbacks=[UsageCallbackHandler(), ToolCallbackHandler()],
        )
        try:
            for attempt in range(1, MAX_AGENT_RETRIES + 1):
                try:
                    result = agent.invoke(
                        {"messages": [{"role": "user", "content": user_message}]},
                        config=config,
                    )
                    last_err = None
                    break
                except Exception as invoke_err:
                    last_err = invoke_err
                    err_msg = str(invoke_err)
                    if "output_parse_failed" in err_msg or "BadRequestError" in type(invoke_err).__name__:
                        logger.warning(
                            "Agent invocation attempt %d/%d failed (retryable): %s",
                            attempt,
                            MAX_AGENT_RETRIES,
                            err_msg[:200],
                        )
                        if attempt < MAX_AGENT_RETRIES:
                            time.sleep(RETRY_BACKOFF_SECONDS * attempt)
                            continue
                    raise
        finally:
            # Retrieval happens inside sub-agent tools, which the orchestrator
            # never sees. The collector is the only place the sources exist.
            sources = stop_collection(citation_token)
            usage_records = stop_usage_collection(usage_token)
            tool_records = stop_tool_collection(tool_token)

        if last_err is not None:
            raise last_err
        if result is None:
            raise RuntimeError("Agent returned no result")

        response_text = result["messages"][-1].content
        # The model often summarises a filing without repeating the page even
        # though the tool returned one. Add a footer only when it cited none.
        response_text = ensure_page_citations(response_text, sources)

        usage = summarise_usage(usage_records)
        tokens_used = usage["total_tokens"]
        if not usage_records:
            # A provider that emits no callbacks still reports its last call
            # here. Keep that number rather than recording zero, and mark it so
            # the harness can tell the two cases apart.
            last_message = result["messages"][-1]
            metadata = getattr(last_message, "response_metadata", None) or {}
            token_usage = metadata.get("token_usage", {}) or {}
            fallback_total = token_usage.get("total_tokens", 0)
            if fallback_total:
                tokens_used = fallback_total
                usage = {
                    "llm_calls": 1,
                    "input_tokens": token_usage.get("prompt_tokens", 0),
                    "output_tokens": token_usage.get("completion_tokens", 0),
                    "total_tokens": fallback_total,
                    "models": [],
                    "calls": [],
                    "fallback": True,
                }

        self.db.add(
            ChatMessage(
                session_id=resolved_session_id,
                role="user",
                content=query,
            )
        )
        self.db.add(
            ChatMessage(
                session_id=resolved_session_id,
                role="assistant",
                content=response_text,
                tokens_used=tokens_used,
            )
        )
        self.db.commit()

        data_sources = [
            DataSource(
                name="EquityAI Research Agent",
                url=f"/chat/sessions/{user_id}",
                data_type="ai_response",
            ).model_dump(),
        ]

        return {
            "response": response_text,
            "sources": sources,
            "tokens_used": tokens_used,
            "usage": usage,
            "tools": tool_records,
            "route": "single_agent" if agent_kind == "single" else route_from(tool_records),
            "agent": agent_kind,
            "session_id": str(resolved_session_id),
            "data_sources": data_sources,
        }

    def list_sessions(self, user_id: UUID, limit: int) -> list[dict[str, Any]]:
        sessions = (
            self.db.query(ChatSession)
            .filter(ChatSession.user_id == user_id)
            .order_by(ChatSession.updated_at.desc())
            .limit(limit)
            .all()
        )
        return [
            {
                "id": str(session.id),
                "title": session.title,
                "context_type": session.context_type,
                "last_message_at": (
                    session.last_message_at.isoformat() if session.last_message_at else None
                ),
                "created_at": session.created_at.isoformat(),
            }
            for session in sessions
        ]
