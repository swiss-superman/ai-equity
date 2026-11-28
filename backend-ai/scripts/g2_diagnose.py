"""Locate where G2 stalls, one stage at a time.

Runs each dependency in isolation with a hard per-stage timeout:

    A  config      which provider/model/base_url is actually used, keys present
    B  provider    Ollama up + model pulled, or the hosted provider's key set
    C  embeddings  does the embedding provider answer
    D  retrieval   does Qdrant return the Reliance chunks (no LLM)
    E  llm         one tiny chat completion, timed
    F  agent       the full deep agent on a short prompt, timed

Usage:

    python scripts/g2_diagnose.py
    python scripts/g2_diagnose.py --skip-agent
    python scripts/g2_diagnose.py --llm-timeout 600 --agent-timeout 900
"""

import argparse
import json
import signal
import sys
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

RESULTS = []


class StageTimeout(TimeoutError):
    pass


def _alarm(seconds):
    def handler(_signum, _frame):
        raise StageTimeout(f"stage exceeded {seconds:.0f}s")

    signal.signal(signal.SIGALRM, handler)
    signal.alarm(max(1, int(seconds)))


def _clear_alarm():
    signal.alarm(0)


def run(name, seconds, fn):
    print(f"\n=== {name} (timeout {seconds:.0f}s) ===")
    started = time.monotonic()
    _alarm(seconds)
    try:
        value = fn()
        elapsed = time.monotonic() - started
        print(f"PASS {name} in {elapsed:.1f}s")
        RESULTS.append((name, "PASS", elapsed))
        return value
    except StageTimeout as exc:
        elapsed = time.monotonic() - started
        print(f"TIMEOUT {name} after {elapsed:.1f}s: {exc}")
        RESULTS.append((name, "TIMEOUT", elapsed))
    except Exception as exc:
        elapsed = time.monotonic() - started
        print(f"FAIL {name} in {elapsed:.1f}s: {type(exc).__name__}: {exc}")
        RESULTS.append((name, "FAIL", elapsed))
    finally:
        _clear_alarm()
    return None


def stage_config():
    from src.config import get_settings

    s = get_settings()
    print(f"llm_provider     : {s.llm_provider}")
    print(f"llm_model        : {s.llm_model!r}")
    print(f"ollama_model     : {s.ollama_model!r}")
    print(f"effective model  : {s.get_llm_model()!r}")
    print(f"ollama_base_url  : {s.ollama_base_url}")
    print(f"embedding        : {s.embedding_provider}:{s.embedding_model}")
    print(f"qdrant_url       : {s.qdrant_url}")
    print(f"max agent steps  : {s.deep_agent_max_steps}")
    print(f"recursion limit  : {s.agent_recursion_limit}")
    for provider, key in (
        ("openai", s.openai_api_key),
        ("deepseek", s.deepseek_api_key),
        ("groq", s.groq_api_key),
        ("tavily", s.tavily_api_key),
    ):
        print(f"{provider + ' key':16}: {'set' if key else 'NOT set'}")
    return s


def stage_provider(settings):
    """Check the configured chat provider is reachable.

    Ollama gets a real /api/tags probe; hosted providers only get a key check,
    because the paid call happens once in stage E and should not be spent twice.
    """
    if settings.llm_provider != "ollama":
        if settings.llm_provider == "openai" and not settings.openai_api_key:
            raise RuntimeError("LLM_PROVIDER=openai but OPENAI_API_KEY is empty")
        if settings.llm_provider == "deepseek" and not settings.deepseek_api_key:
            raise RuntimeError("LLM_PROVIDER=deepseek but DEEPSEEK_API_KEY is empty")
        if settings.llm_provider == "groq" and not settings.groq_api_key:
            raise RuntimeError("LLM_PROVIDER=groq but GROQ_API_KEY is empty")
        print(f"provider : {settings.llm_provider} (hosted, key present)")
        print(f"model    : {settings.get_llm_model()}")
        return []

    url = settings.ollama_base_url.rstrip("/") + "/api/tags"
    with urllib.request.urlopen(url, timeout=10) as response:
        body = json.loads(response.read().decode())

    names = [m.get("name", "") for m in body.get("models", [])]
    print("models:", ", ".join(names) or "(none)")

    wanted = settings.get_llm_model()
    match = [n for n in names if n == wanted or n.split(":")[0] == wanted.split(":")[0]]
    if not match:
        print(f"WARNING: {wanted!r} is not in /api/tags — Ollama will have to pull it")
        print("         or you must change LLM_MODEL / OLLAMA_MODEL")
    return names


def stage_embeddings(settings):
    if settings.embedding_provider != "ollama":
        if not settings.openai_api_key:
            raise RuntimeError("EMBEDDING_PROVIDER=openai but OPENAI_API_KEY is empty")
        print("embedding provider:", settings.embedding_provider, "(hosted)")
        return {"ok": True}

    from src.services.vector_service import VectorService

    health = VectorService().health_check()
    print("embedding health:", health)
    if not health.get("ok"):
        raise RuntimeError("embedding probe returned a zero vector")
    return health


def stage_retrieval():
    from src.db.database import SessionLocal
    from src.db.models import Company
    from src.services.vector_service import VectorService

    db = SessionLocal()
    try:
        company = db.query(Company).filter(Company.ticker_nse == "RELIANCE").first()
        if company is None:
            raise RuntimeError("RELIANCE not found in the database")
        company_id = company.id
        print("company:", company.name, company_id)
    finally:
        db.close()

    hits = VectorService().search_company_filings(
        company_id=company_id,
        query="revenue growth",
        limit=5,
    )
    print(f"hits: {len(hits)}")
    for hit in hits:
        print("  score", round(hit.get("score") or 0, 4),
              "| page", hit.get("page_number"),
              "|", (hit.get("text") or "")[:90].replace("\n", " "))
    if not hits:
        raise RuntimeError("retrieval returned nothing — check company_id and Qdrant")
    return hits


def stage_llm():
    from src.llm import get_llm

    llm = get_llm(temperature=0.0)
    print("invoking", type(llm).__name__, getattr(llm, "model", "?"))
    reply = llm.invoke("Reply with exactly one word: OK")
    content = getattr(reply, "content", reply)
    print("reply:", str(content)[:200])
    return content


def stage_agent(query):
    from src.agents.orchestrator import build_research_agent

    agent = build_research_agent()
    print("agent:", type(agent).__name__)
    result = agent.invoke(
        {"messages": [{"role": "user", "content": query}]},
        config={"configurable": {"thread_id": "g2-diagnose"}},
    )
    messages = result.get("messages", [])
    final = messages[-1] if messages else None
    content = getattr(final, "content", "")
    print(f"messages: {len(messages)}")
    print("final:", str(content)[:800])
    return content


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--skip-agent", action="store_true")
    parser.add_argument(
        "--query",
        default="What was Reliance Industries' revenue growth in the latest annual report?",
    )
    parser.add_argument("--llm-timeout", type=float, default=300.0)
    parser.add_argument("--agent-timeout", type=float, default=600.0)
    args = parser.parse_args()

    settings = run("A config", 10, stage_config)
    run("B provider", 20, lambda: stage_provider(settings))
    run("C embeddings", 120, lambda: stage_embeddings(settings))
    run("D retrieval", 60, stage_retrieval)
    run("E llm", args.llm_timeout, stage_llm)
    if not args.skip_agent:
        run("F agent", args.agent_timeout, lambda: stage_agent(args.query))

    print("\n=== summary ===")
    for name, status, elapsed in RESULTS:
        print(f"{status:8} {name:14} {elapsed:7.1f}s")

    failed = [name for name, status, _ in RESULTS if status != "PASS"]
    if failed:
        print("\nfirst failing stage:", failed[0])
        print("fix that stage before touching the API")
        return 1
    print("\nall stages passed — the API should answer")
    return 0


if __name__ == "__main__":
    sys.exit(main())
