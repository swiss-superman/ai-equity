"""Live G2 trace: show every agent step, tool call, and tool result.

`g2_query.py` only shows the final answer. When the answer is wrong the
question is always the same: did the agent retrieve anything at all, and if so
what did the tool return? This prints the whole message list in order.

    python scripts/g2_trace.py
    python scripts/g2_trace.py --query "What was Reliance's revenue growth?"
    python scripts/g2_trace.py --no-agent      # retrieval only, no LLM cost

Requires the API's dependencies (Postgres, Qdrant, embeddings, and the
configured chat provider).
"""

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

MAX_CHARS = 1200


def _short(value, limit=MAX_CHARS):
    text = value if isinstance(value, str) else json.dumps(value, default=str)
    if len(text) <= limit:
        return text
    return text[:limit] + f"... (+{len(text) - limit} chars)"


def _resolve_user_id(username):
    import uuid

    try:
        return uuid.UUID(username)
    except ValueError:
        pass

    from src.db.database import SessionLocal
    from src.db.models import User

    db = SessionLocal()
    try:
        user = db.query(User).filter(User.username == username).first()
        if user is None:
            user = db.query(User).filter(User.email == username).first()
        if user is None:
            raise SystemExit(f"No user with username/email {username!r}")
        return user.id
    finally:
        db.close()


def retrieval_only(query):
    """Call the retrieval service directly, with no model in the loop."""
    from src.db.database import SessionLocal
    from src.db.models import Company
    from src.services.vector_service import VectorService

    db = SessionLocal()
    try:
        company = db.query(Company).filter(Company.ticker_nse == "RELIANCE").first()
        if company is None:
            raise SystemExit("RELIANCE is not in the companies table")
        print(f"company : {company.name} ({company.ticker_nse}) {company.id}")
        company_id = company.id
    finally:
        db.close()

    hits = VectorService().search_company_filings(
        company_id=company_id,
        query=query,
        limit=5,
    )
    print(f"hits    : {len(hits)}")
    for hit in hits:
        print(
            "  score",
            round(hit.get("score") or 0, 4),
            "| page",
            hit.get("page_number"),
            "|",
            _short(hit.get("text") or "", 120).replace("\n", " "),
        )
    return hits


def trace_agent(query, user_id, expertise, thread_id):
    from src.agents.orchestrator import build_research_agent
    from src.domains.chat.service import _agent_config, _document_in_scope
    from src.services.citation_collector import start_collection, stop_collection

    message = (
        f"{query}\n\n"
        f"[Context: user_id={user_id}, upload_id=none, "
        f"expertise_level={expertise}]"
    )

    include_doc = _document_in_scope(query, None)
    print(f"doc-insight mounted: {include_doc}")

    agent = build_research_agent(include_doc_insight=include_doc)
    token = start_collection()
    try:
        result = agent.invoke(
            {"messages": [{"role": "user", "content": message}]},
            config=_agent_config(thread_id),
        )
    finally:
        sources = stop_collection(token)

    print(f"\nsources collected: {len(sources)}")
    for source in sources:
        print(
            "  ",
            source.get("type"),
            "| page",
            source.get("page_number"),
            "| score",
            source.get("score"),
            "|",
            _short(source.get("text") or "", 90).replace("\n", " "),
        )

    messages = result.get("messages", [])
    print(f"\nmessages: {len(messages)}\n")

    for index, msg in enumerate(messages, 1):
        role = getattr(msg, "type", type(msg).__name__)
        name = getattr(msg, "name", None)
        header = f"[{index:02d}] {role}" + (f" ({name})" if name else "")
        print(header)

        for call in getattr(msg, "tool_calls", None) or []:
            print(f"     -> tool_call {call.get('name')} {_short(call.get('args'), 400)}")

        content = getattr(msg, "content", "")
        if content:
            text = content if isinstance(content, str) else json.dumps(content, default=str)
            print("     " + text.replace("\n", "\n     ")[:MAX_CHARS])
        print()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--query",
        default="What was Reliance Industries' revenue growth in the latest annual report?",
    )
    parser.add_argument("--user", default="testuser", help="username, email, or UUID")
    parser.add_argument("--expertise", default="intermediate")
    parser.add_argument("--thread-id", default="g2-trace")
    parser.add_argument(
        "--no-agent",
        action="store_true",
        help="only run retrieval; no LLM call and no cost",
    )
    args = parser.parse_args()

    print("=== retrieval (no model) ===")
    retrieval_only(args.query)

    if args.no_agent:
        return 0

    user_id = _resolve_user_id(args.user)
    print(f"\n=== agent (user {user_id}) ===")
    trace_agent(args.query, user_id, args.expertise, args.thread_id)
    return 0


if __name__ == "__main__":
    sys.exit(main())
