"""``process_query`` must return the citations its tools actually produced.

The orchestrator cannot see sub-agent tool results, so the only way
``/chat/query`` can return ``sources`` is for the retrieval tools to record
into the request-scoped collector and for the service to read it back.
"""

import uuid

import pytest
from langchain_core.messages import AIMessage

from src.domains.chat import service as chat_service
from src.domains.chat.service import ChatService
from src.db.models import ChatSession, User
from src.services import citation_collector as cc


class _Result:
    def __init__(self, value):
        self._value = value

    def filter(self, *_args, **_kwargs):
        return self

    def first(self):
        return self._value


class _StubDB:
    def __init__(self, session):
        self.session = session
        self.added = []
        self.commits = 0

    def query(self, model):
        if model is User:
            return _Result(object())  # an existing user
        if model is ChatSession:
            return _Result(self.session)
        return _Result(None)

    def add(self, obj):
        self.added.append(obj)

    def flush(self):
        pass

    def commit(self):
        self.commits += 1

    def refresh(self, _obj):
        pass


class _FakeAgent:
    def __init__(self, hits=(), content="Revenue grew 20% to ₹80,000 Cr."):
        self.hits = list(hits)
        self.content = content
        self.calls = 0

    def invoke(self, _payload, config=None):
        self.calls += 1
        cc.record(self.hits, kind="filing")
        return {
            "messages": [
                AIMessage(
                    content=self.content,
                    response_metadata={"token_usage": {"total_tokens": 42}},
                )
            ]
        }


def _hit():
    return {
        "text": "Revenue has grown by 20% to ₹80,000 Cr.",
        "score": 0.74,
        "filing_id": "f1",
        "filing_type": "annual_report",
        "company": "Reliance Industries",
        "section": "management_discussion_and_analysis",
        "page_number": 1,
        "page_end": 1,
    }


@pytest.fixture(autouse=True)
def _clean_context():
    cc.reset()
    yield
    cc.reset()


def _run(monkeypatch, agent, session_id=None):
    session_id = session_id or uuid.uuid4()
    session = ChatSession(id=session_id, user_id=uuid.uuid4(), title="t")
    db = _StubDB(session)
    monkeypatch.setattr(chat_service, "build_research_agent", lambda **_kw: agent)

    result = ChatService(db).process_query(
        user_id=uuid.uuid4(),
        query="What was Reliance Industries' revenue growth?",
        expertise_level="intermediate",
        session_id=session_id,
        upload_id=None,
    )
    return result, db


def test_retrieval_hits_are_returned_as_sources(monkeypatch):
    result, _db = _run(monkeypatch, _FakeAgent(hits=[_hit()]))

    assert len(result["sources"]) == 1
    source = result["sources"][0]
    assert source["type"] == "filing"
    assert source["page_number"] == 1
    assert source["company"] == "Reliance Industries"
    assert "20%" in source["text"]


def test_a_turn_without_retrieval_returns_no_sources(monkeypatch):
    result, _db = _run(monkeypatch, _FakeAgent())

    assert result["sources"] == []


def test_sources_do_not_leak_between_turns(monkeypatch):
    agent = _FakeAgent(hits=[_hit()])
    first, _db = _run(monkeypatch, agent)
    assert len(first["sources"]) == 1

    second, _db = _run(monkeypatch, _FakeAgent())
    assert second["sources"] == []


def test_the_response_is_persisted_with_its_token_count(monkeypatch):
    result, db = _run(monkeypatch, _FakeAgent(hits=[_hit()]))

    assert result["tokens_used"] == 42
    assert any(
        getattr(message, "role", None) == "assistant" for message in db.added
    )


def test_the_collector_is_reset_even_when_the_agent_fails(monkeypatch):
    class _Broken:
        def invoke(self, _payload, config=None):
            raise RuntimeError("boom")

    with pytest.raises(RuntimeError):
        _run(monkeypatch, _Broken())

    assert not cc.collecting()


def test_the_answer_gets_a_page_citation_when_the_prose_has_none(monkeypatch):
    result, _db = _run(monkeypatch, _FakeAgent(hits=[_hit()]))

    assert "**Sources**" in result["response"]
    assert "page 1" in result["response"]


def test_an_answer_that_already_cites_a_page_is_not_duplicated(monkeypatch):
    result, _db = _run(
        monkeypatch,
        _FakeAgent(hits=[_hit()], content="Revenue grew 20% (page 1)."),
    )

    assert result["response"].count("page 1") == 1
    assert "**Sources**" not in result["response"]
