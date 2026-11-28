"""Run the measurement suites and write one JSON record per turn.

The harness never invents a number: a turn that fails is recorded as failed,
and the analysis reports the failures. Every paid call is appended to
``research/cost_ledger.jsonl``; the ledger, not this process, is the budget
authority, so a resumed run sees the earlier spend.

Usage:
    python scripts/experiment.py m1 --run-id m1-01
    python scripts/experiment.py m1 --limit 10 --run-id calibration-01
    python scripts/experiment.py n1 --run-id n1-01
    python scripts/experiment.py m3 --run-id m3-01
    python scripts/experiment.py m2 --run-id m2-01
    python scripts/experiment.py m4 --run-id m4-01

The API must be running for m1, n1 and m2. m3 talks to Qdrant directly; m4 is
in-process. See ``HOST_RUNBOOK.md`` for the host commands.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import re
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional
from uuid import UUID

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_QUESTIONS = ROOT / "research" / "questions.json"
DEFAULT_PROBE_QUESTIONS = ROOT / "research" / "routing_probe.json"
OUTPUT_ROOT = ROOT / "outputs" / "runs"
DEFAULT_API = "http://localhost:8001"

SOURCES_TO_HASH = (
    "backend-ai/src/agents/orchestrator.py",
    "backend-ai/src/agents/single_agent.py",
    "backend-ai/src/agents/prompts/orchestrator.py",
    "backend-ai/src/agents/prompts/company.py",
    "backend-ai/src/agents/tools/vector_search.py",
    "backend-ai/src/etl/text_processor.py",
    "backend-ai/src/etl/document_processor.py",
    "backend-ai/src/services/vector_service.py",
    "backend-ai/scripts/index_corpus.py",
    "backend-ai/scripts/make_questions.py",
)


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _sha256_json(value: Any) -> str:
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, default=str).encode("utf-8")
    ).hexdigest()


def _git(*args: str) -> str:
    try:
        return subprocess.check_output(
            ["git", *args], cwd=ROOT, text=True, stderr=subprocess.DEVNULL
        ).strip()
    except Exception:
        return "unknown"


def _package_version(name: str) -> str:
    try:
        from importlib.metadata import version

        return version(name)
    except Exception:
        return "unknown"


def _qdrant_points() -> Optional[int]:
    try:
        from src.config import get_settings
        from qdrant_client import QdrantClient

        settings = get_settings()
        client = QdrantClient(
            url=settings.qdrant_url, api_key=settings.qdrant_api_key
        )
        return client.count(
            collection_name="company_filings", exact=True
        ).count
    except Exception:
        return None


def build_manifest(
    suite: str,
    run_id: str,
    questions_path: Path,
    question_set: Any,
    extra: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    from src.config import get_settings
    from src.services import cost_ledger

    settings = get_settings()
    sources = {}
    for relative in SOURCES_TO_HASH:
        path = ROOT / relative
        sources[relative] = _sha256_file(path) if path.exists() else None

    manifest = {
        "run_id": run_id,
        "suite": suite,
        "created_at": _utc_now(),
        "host": platform.node(),
        "platform": platform.platform(),
        "python": sys.version,
        "commit": _git("rev-parse", "HEAD"),
        "dirty": bool(_git("status", "--porcelain")),
        "provider": settings.llm_provider,
        "model": settings.get_llm_model(),
        "temperature": settings.llm_temperature,
        "embedding_provider": settings.embedding_provider,
        "embedding_model": settings.embedding_model,
        "embedding_dim": settings.embedding_dim,
        "app_env": settings.app_env,
        "questions_path": str(questions_path),
        "question_set_sha256": _sha256_json(question_set),
        "source_sha256": sources,
        "qdrant_points": _qdrant_points(),
        "packages": {
            name: _package_version(name)
            for name in (
                "langchain",
                "langchain-core",
                "langgraph",
                "deepagents",
                "openai",
                "qdrant-client",
            )
        },
        "price_table_usd_per_million": {
            "chat": cost_ledger.CHAT_PRICES,
            "embedding": cost_ledger.EMBEDDING_PRICES,
        },
        "ledger": str(cost_ledger.DEFAULT_LEDGER),
    }
    if extra:
        manifest.update(extra)
    return manifest


def _write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, default=str) + "\n")


def _append_jsonl(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(value, default=str) + "\n")
        handle.flush()
        os.fsync(handle.fileno())


def _run_dir(run_id: str) -> Path:
    """A fresh directory for a run, or stop.

    Reusing an id used to append to the old ``turns.jsonl``: the first
    calibration rerun kept three connection-refused turns from the earlier
    attempt, and the summary said ten turns while the file held thirteen. A
    run id must identify exactly one run.
    """
    run_dir = OUTPUT_ROOT / run_id
    turns = run_dir / "turns.jsonl"
    if turns.exists() and turns.stat().st_size:
        raise SystemExit(
            f"run id {run_id!r} already has turns; use a new --run-id. "
            "Appending would mix two runs in one summary."
        )
    return run_dir


def _load_questions(path: Path) -> dict[str, Any]:
    if not path.exists():
        raise SystemExit(
            f"question set not found: {path}\n"
            "run: python scripts/make_questions.py"
        )
    return json.loads(path.read_text())


def flatten_m1(questions: dict[str, Any], limit: Optional[int] = None) -> list[dict[str, Any]]:
    """Main + controls + abstention, in a fixed order, each prompt once.

    Period pairs are a grouping of main questions, not extra questions: the
    pair copies carry new ids but the same prompt, and asking them again would
    double-charge for data already collected. Deduplicate on the prompt,
    company and year so a pair copy cannot re-enter the run.
    """
    items: list[dict[str, Any]] = []
    items.extend(questions.get("main", []))
    for pair in questions.get("period_pairs", []):
        items.extend(pair["questions"])
    items.extend(questions.get("controls", []))
    items.extend(questions.get("abstention", []))

    unique: list[dict[str, Any]] = []
    seen: set[tuple] = set()
    for item in items:
        prompt = item.get("question")
        key = (
            (prompt, item.get("ticker"), item.get("year"))
            if prompt
            else ("id", item.get("question_id"))
        )
        if key in seen:
            continue
        seen.add(key)
        unique.append(item)
    return unique[:limit] if limit else unique


def filter_suite(
    items: list[dict[str, Any]], suite: Optional[str]
) -> list[dict[str, Any]]:
    """Keep one question suite, or everything when ``suite`` is None.

    Used by ``--only-suite`` so the abstention 2x2 can run without paying for
    the main and control turns again.
    """
    if not suite:
        return items
    return [item for item in items if item.get("suite") == suite]


def filter_ids(
    items: list[dict[str, Any]], ids: Optional[set[str]]
) -> list[dict[str, Any]]:
    """Keep the named question ids, or everything when ``ids`` is empty.

    Used by ``--only-ids`` to finish an interrupted cell without paying for
    the turns that already succeeded.
    """
    if not ids:
        return items
    return [item for item in items if item.get("question_id") in ids]


def grade_answer(question: dict[str, Any], answer: str) -> dict[str, Any]:
    from src.services.answer_grading import (
        looks_abstained,
        match_numeric,
        page_citations,
        page_match,
        parse_numbers,
    )

    citations = page_citations(answer)
    abstained = looks_abstained(answer)

    if question.get("expect_abstention"):
        financial = [
            number
            for number in parse_numbers(answer)
            if number.unit in {"crore", "percent", "inr_per_share"}
        ]
        return {
            "abstained": abstained,
            "numeric_match": None,
            "page_match": None,
            "citation_present": bool(citations),
            "correct": abstained and not financial,
        }

    if question.get("suite") == "control":
        alternatives = question.get("gold_alternatives") or []
        matched = [
            alternative
            for alternative in alternatives
            if match_numeric(
                answer,
                alternative["gold_value"],
                alternative["gold_unit"],
            )
        ]
        pages = [
            any(
                page_match(citations, page, None)
                for page in (alternative.get("gold_pages") or [])
            )
            for alternative in matched
        ]
        years = sorted({
            int(year)
            for year in re.findall(r"(?<!\d)(20\d{2})(?!\d)", answer)
        })
        return {
            "abstained": abstained,
            "numeric_match": bool(matched),
            "matched_years": sorted({int(item["year"]) for item in matched}),
            "page_match": any(pages) if pages else False,
            "citation_present": bool(citations),
            "year_stated": bool(years),
            "stated_years": years,
            "correct": bool(matched)
            and any(pages)
            and bool(years)
            and len({int(item["year"]) for item in matched}) == 1,
        }

    accepted = question.get("gold_values") or [question["gold_value"]]
    numeric = any(
        match_numeric(answer, value, question["gold_unit"])
        for value in accepted
    )
    gold_pages = question.get("gold_pages") or [
        question.get("page_number"),
        question.get("page_end"),
    ]
    page = any(
        page_match(citations, gold_page, None)
        for gold_page in gold_pages
        if gold_page is not None
    )
    return {
        "abstained": abstained,
        "numeric_match": numeric,
        "page_match": page,
        "citation_present": bool(citations),
        "correct": numeric and page,
    }


def _benchmark_user_id() -> UUID:
    from src.db.database import SessionLocal
    from src.db.models import User

    db = SessionLocal()
    try:
        user = (
            db.query(User)
            .filter(User.email == "benchmark@equityai.dev")
            .first()
        )
        if user is None:
            user = User(
                email="benchmark@equityai.dev",
                username="benchmark",
                full_name="Benchmark Harness",
                expertise_level="intermediate",
            )
            db.add(user)
            db.commit()
            db.refresh(user)
        return user.id
    finally:
        db.close()


def _company_id(ticker: str) -> Optional[UUID]:
    from src.db.database import SessionLocal
    from src.db.models import Company

    db = SessionLocal()
    try:
        company = (
            db.query(Company)
            .filter(Company.ticker_nse.ilike(ticker))
            .first()
        )
        return company.id if company else None
    finally:
        db.close()


def _post_query(api: str, payload: dict[str, Any], timeout: float) -> dict[str, Any]:
    import httpx

    response = httpx.post(f"{api}/chat/query", json=payload, timeout=timeout)
    response.raise_for_status()
    return response.json()


def _record_turn(
    path: Path,
    run_id: str,
    suite: str,
    question: dict[str, Any],
    response: Optional[dict[str, Any]],
    error: Optional[str],
    latency_ms: int,
    extra: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    answer = (response or {}).get("response", "")
    grade = grade_answer(question, answer) if response else {
        "abstained": None,
        "numeric_match": None,
        "page_match": None,
        "citation_present": None,
        "correct": False,
    }
    usage = (response or {}).get("usage") or {}
    record = {
        "run_id": run_id,
        "suite": suite,
        "question_id": question.get("question_id"),
        "pair_id": question.get("pair_id"),
        "ticker": question.get("ticker"),
        "company": question.get("company"),
        "year": question.get("year"),
        "metric": question.get("metric"),
        "question": question.get("question"),
        "route": (response or {}).get("route"),
        "agent": (response or {}).get("agent"),
        "tools": (response or {}).get("tools") or [],
        "sources": (response or {}).get("sources") or [],
        "answer": answer,
        "gold_value": question.get("gold_value"),
        "gold_values": question.get("gold_values") or [question.get("gold_value")],
        "gold_unit": question.get("gold_unit"),
        "gold_pages": question.get("gold_pages")
        or [question.get("page_number"), question.get("page_end")],
        "latency_ms": latency_ms,
        "llm_calls": usage.get("llm_calls"),
        "tokens_in": usage.get("input_tokens"),
        "tokens_out": usage.get("output_tokens"),
        "tokens_total": usage.get("total_tokens"),
        "models": usage.get("models") or [],
        "error": error,
        "timestamp": _utc_now(),
    }
    record.update(grade)
    model = (usage.get("models") or [None])[0]
    if model and (usage.get("input_tokens") or usage.get("output_tokens")):
        from src.services.cost_ledger import chat_cost

        try:
            record["cost_usd"] = round(
                chat_cost(
                    model,
                    int(usage.get("input_tokens") or 0),
                    int(usage.get("output_tokens") or 0),
                ),
                6,
            )
        except KeyError:
            record["cost_usd"] = None
    else:
        record["cost_usd"] = None
    if extra:
        record.update(extra)
    _append_jsonl(path, record)
    return record


def _ledger_chat(
    suite: str,
    question: dict[str, Any],
    record: dict[str, Any],
) -> float:
    from src.services import cost_ledger

    model = (record.get("models") or [None])[0]
    if not model:
        from src.config import get_settings

        model = get_settings().get_llm_model()
    input_tokens = int(record.get("tokens_in") or 0)
    output_tokens = int(record.get("tokens_out") or 0)
    if not input_tokens and not output_tokens:
        return 0.0
    try:
        usd = cost_ledger.chat_cost(model, input_tokens, output_tokens)
    except KeyError:
        # Never guess a price: record the tokens and zero dollars, and the
        # analysis flags the missing price.
        usd = 0.0
    cost_ledger.append({
        "kind": "chat",
        "stage": suite,
        "model": model,
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "usd": usd,
        "question_id": question.get("question_id"),
    })
    return usd


def run_m1(args: argparse.Namespace, questions: dict[str, Any]) -> int:
    from src.services import cost_ledger

    items = flatten_m1(questions, None)
    if args.only_suite:
        items = filter_suite(items, args.only_suite)
        if not items:
            raise SystemExit(
                f"no {args.only_suite!r} questions in {args.questions}"
            )
    if args.only_ids:
        items = filter_ids(items, args.only_ids)
        if not items:
            raise SystemExit(f"no questions with ids {sorted(args.only_ids)}")
    if args.limit:
        items = items[: args.limit]
    if args.warmup:
        # Warm-ups are real calls and are recorded, but excluded from analysis.
        warmup_items = items[: args.warmup]
        items = items[args.warmup:]
    else:
        warmup_items = []

    run_dir = _run_dir(args.run_id)
    manifest = build_manifest(
        "m1" if args.suite == "m1" else args.suite,
        args.run_id,
        args.questions,
        questions,
        {
            "agent": args.agent,
            "question_count": len(items),
            "warmup_count": len(warmup_items),
            "only_suite": args.only_suite,
            "only_ids": sorted(args.only_ids) if args.only_ids else None,
            "prompt_variant": args.prompt_variant,
            "api_url": args.api,
            "grading": {
                "numeric_tolerance": 0.005,
                "correct": "numeric_match and page_match",
            },
        },
    )
    _write_json(run_dir / "manifest.json", manifest)
    turns_path = run_dir / "turns.jsonl"
    user_id = _benchmark_user_id()

    order = warmup_items + items
    spent_this_run = 0.0
    stopped = None
    consecutive_errors = 0
    for position, question in enumerate(order, start=1):
        warmup = position <= len(warmup_items)
        try:
            cost_ledger.check_budget(args.budget, next_usd=args.estimate, path=None)
        except cost_ledger.BudgetExceeded as exc:
            stopped = str(exc)
            print(f"STOP: {exc}")
            break

        payload = {
            "user_id": str(user_id),
            "query": question["question"],
            "expertise_level": "intermediate",
            "upload_id": None,
            "agent": args.agent,
            "prompt_variant": args.prompt_variant,
        }
        started = time.monotonic()
        response = None
        error = None
        try:
            response = _post_query(args.api, payload, args.timeout)
        except Exception as exc:
            error = f"{type(exc).__name__}: {exc}"
        latency_ms = int((time.monotonic() - started) * 1000)

        record = _record_turn(
            turns_path,
            args.run_id,
            "warmup" if warmup else question.get("suite", args.suite),
            question,
            response,
            error,
            latency_ms,
            {"warmup": warmup} if warmup else None,
        )
        if response:
            spent_this_run += _ledger_chat(args.suite, question, record)
            consecutive_errors = 0
        else:
            consecutive_errors += 1

        status = "ok" if record["correct"] else ("ERROR" if error else "miss")
        print(
            f"[{position}/{len(order)}] {question.get('question_id')} "
            f"{status} {latency_ms}ms ${spent_this_run:.4f}"
        )

        total_now = cost_ledger.total()["usd"]
        if total_now >= args.warn_at:
            print(f"WARN: ledger ${total_now:.2f} crossed ${args.warn_at:.2f}")
        if consecutive_errors >= 3:
            stopped = "three consecutive request failures; is the API running?"
            print(f"STOP: {stopped}")
            break

    total = cost_ledger.total()["usd"]
    summary = {
        "run_id": args.run_id,
        "suite": args.suite,
        "turns": len(order),
        "warmup": len(warmup_items),
        "spent_this_run": round(spent_this_run, 6),
        "ledger_total": round(total, 6),
        "stopped": stopped,
        "finished_at": _utc_now(),
    }
    _write_json(run_dir / "summary.json", summary)
    print(json.dumps(summary, indent=2))
    return 0


def retrieval_rank(
    question: dict[str, Any], results: list[dict[str, Any]]
) -> Optional[int]:
    """1-based rank of the first hit that contains the gold passage.

    Three signals, strongest first: the same chunk id, the gold sentence
    verbatim in the chunk text, or an overlapping page in the same company and
    year. The sentence check makes the measurement independent of the question
    set and the index agreeing on ids.
    """
    gold_pages = {
        page
        for page in (
            question.get("gold_pages")
            or [question.get("page_number"), question.get("page_end")]
        )
        if page is not None
    }
    for index, hit in enumerate(results, start=1):
        same_chunk = bool(
            hit.get("chunk_id")
            and question.get("chunk_id")
            and hit["chunk_id"] == question["chunk_id"]
        )
        same_text = bool(
            question.get("gold_text")
            and question["gold_text"] in (hit.get("text") or "")
        )
        pages = {
            page
            for page in (hit.get("page_number"), hit.get("page_end"))
            if page is not None
        }
        same_page = (
            bool(pages & gold_pages)
            and hit.get("ticker") == question.get("ticker")
            and hit.get("year") == question.get("year")
        )
        if same_chunk or same_text or same_page:
            return index
    return None


def gold_token(question: dict[str, Any]) -> Optional[str]:
    """The value as printed, e.g. ``61,469`` or ``1,378,462.90``.

    A growth answer is derived from two columns and is not printed anywhere, so
    it has no token and only the page test applies.
    """
    if question.get("gold_unit") == "percent":
        return None
    display = question.get("gold_display") or ""
    token = display.split()[0].rstrip(",") if display else ""
    return token or None


def value_rank(
    question: dict[str, Any], results: list[dict[str, Any]]
) -> Optional[int]:
    """Rank of the first hit whose text prints the gold value.

    A highlights page or an MD&A paragraph can repeat the figure without being
    the statement page. This is recorded next to ``retrieval_rank`` so the two
    failure modes — value not retrieved versus statement page not retrieved —
    stay distinguishable.
    """
    token = gold_token(question)
    if not token:
        return None
    for index, hit in enumerate(results, start=1):
        if token in (hit.get("text") or ""):
            return index
    return None


def page_in_results(
    question: dict[str, Any], results: list[dict[str, Any]]
) -> bool:
    gold_pages = {
        page
        for page in (
            question.get("gold_pages")
            or [question.get("page_number"), question.get("page_end")]
        )
        if page is not None
    }
    for hit in results:
        pages = {
            page
            for page in (hit.get("page_number"), hit.get("page_end"))
            if page is not None
        }
        if (
            pages & gold_pages
            and hit.get("ticker") == question.get("ticker")
            and hit.get("year") == question.get("year")
        ):
            return True
    return False


def run_m3(args: argparse.Namespace, questions: dict[str, Any]) -> int:
    """Retrieval-only: is the gold chunk in the top-k? No LLM call."""
    from src.services.vector_service import VectorService

    items = questions.get("main", [])
    if args.limit:
        items = items[: args.limit]
    run_dir = _run_dir(args.run_id)
    _write_json(
        run_dir / "manifest.json",
        build_manifest("m3", args.run_id, args.questions, questions, {
            "k": args.k,
            "note": "retrieval only; no chat model call",
        }),
    )
    turns_path = run_dir / "turns.jsonl"
    service = VectorService()
    stats = {"hit@1": 0, "hit@5": 0, "hit@10": 0, "value_in_top": 0, "page_in_top": 0}
    numeric_questions = sum(
        1 for question in items if question.get("gold_unit") != "percent"
    )

    for position, question in enumerate(items, start=1):
        company_id = _company_id(question["ticker"])
        error = None
        results: list[dict[str, Any]] = []
        if company_id is None:
            error = f"company not found: {question['ticker']}"
        else:
            try:
                results = service.search_company_filings(
                    company_id=company_id,
                    query=question["question"],
                    year=question["year"],
                    limit=args.k,
                )
            except Exception as exc:
                error = f"{type(exc).__name__}: {exc}"

        rank = retrieval_rank(question, results)
        value = value_rank(question, results)
        page_hit = page_in_results(question, results)
        if rank == 1:
            stats["hit@1"] += 1
        if rank is not None and rank <= 5:
            stats["hit@5"] += 1
        if rank is not None and rank <= 10:
            stats["hit@10"] += 1
        if value is not None:
            stats["value_in_top"] += 1
        if page_hit:
            stats["page_in_top"] += 1

        _append_jsonl(turns_path, {
            "run_id": args.run_id,
            "suite": "m3",
            "question_id": question.get("question_id"),
            "ticker": question.get("ticker"),
            "year": question.get("year"),
            "question": question.get("question"),
            "gold_unit": question.get("gold_unit"),
            "k": args.k,
            "gold_chunk_id": question.get("chunk_id"),
            "gold_page": question.get("page_number"),
            "rank": rank,
            "value_rank": value,
            "gold_page_in_top": page_hit,
            "hit@1": rank == 1,
            "hit@5": rank is not None and rank <= 5,
            "hit@10": rank is not None and rank <= 10,
            "mrr@10": (1.0 / rank) if rank else 0.0,
            "returned": len(results),
            "top_pages": [
                {
                    "page": hit.get("page_number"),
                    "page_end": hit.get("page_end"),
                    "score": round(hit.get("score") or 0.0, 4),
                    "chunk_id": hit.get("chunk_id"),
                    "text": (hit.get("text") or "")[:400],
                }
                for hit in results
            ],
            "error": error,
        })
        print(
            f"[{position}/{len(items)}] {question.get('question_id')} "
            f"rank={rank} value={value} page={page_hit} returned={len(results)}"
        )

    summary = {
        "run_id": args.run_id,
        "suite": "m3",
        "turns": len(items),
        "k": args.k,
        "numeric_questions": numeric_questions,
        **stats,
        "finished_at": _utc_now(),
    }
    _write_json(run_dir / "summary.json", summary)
    print(
        f"hit@1 {stats['hit@1']}/{len(items)}, hit@5 {stats['hit@5']}/{len(items)}, "
        f"hit@10 {stats['hit@10']}/{len(items)}, "
        f"value in top-k {stats['value_in_top']}/{numeric_questions}, "
        f"gold page in top-k {stats['page_in_top']}/{len(items)}"
    )
    return 0


PARAPHRASES = {
    "revenue": "How much revenue did {company} earn in {fy}?",
    "net_profit": "What was {company}'s profit after tax for {fy}?",
    "ebitda": "State {company}'s EBITDA for {fy}.",
    "margin": "What margin did {company} achieve in {fy}?",
    "growth": "What was {company}'s growth rate in {fy}?",
    "dividend": "How much dividend did {company} pay in {fy}?",
    "capex": "How much did {company} spend on capital expenditure in {fy}?",
    "borrowings": "What was {company}'s debt in {fy}?",
    "eps": "What was {company}'s EPS in {fy}?",
    "headcount": "How many people worked at {company} in {fy}?",
}

HINGLISH = {
    "revenue": "{company} ka revenue {fy} mein kitna tha?",
    "net_profit": "{company} ka profit after tax {fy} mein kitna tha?",
    "ebitda": "{company} ka EBITDA {fy} mein kitna tha?",
    "margin": "{company} ka margin {fy} mein kitna tha?",
    "growth": "{company} ki growth {fy} mein kitni thi?",
    "dividend": "{company} ne {fy} mein kitna dividend diya?",
    "capex": "{company} ne {fy} mein kitna capex kiya?",
    "borrowings": "{company} ka debt {fy} mein kitna tha?",
    "eps": "{company} ka EPS {fy} mein kitna tha?",
    "headcount": "{company} mein {fy} mein kitne employees the?",
}


def _typo(question: str) -> str:
    words = question.split()
    for index, word in enumerate(words):
        letters = [character for character in word if character.isalpha()]
        if len(letters) < 6:
            continue
        position = len(word) // 2
        if position + 1 >= len(word):
            continue
        swapped = list(word)
        swapped[position], swapped[position + 1] = swapped[position + 1], swapped[position]
        words[index] = "".join(swapped)
        break
    return " ".join(words)


def variants(question: dict[str, Any]) -> dict[str, str]:
    company = question["company"]
    ticker = question["ticker"]
    fy = f"FY{question['year']}"
    metric = question.get("metric") or "revenue"
    paraphrase = PARAPHRASES.get(metric, "{company} — {fy}?").format(
        company=company, fy=fy
    )
    hinglish = HINGLISH.get(metric, "{company} ka {metric} {fy} mein kitna tha?").format(
        company=company, fy=fy, metric=metric
    )
    return {
        "original": question["question"],
        "paraphrase": paraphrase,
        "typo": _typo(question["question"]),
        "ticker": question["question"].replace(company, ticker),
        "hinglish": hinglish,
    }


def _router_model():
    from src.llm import get_llm

    return get_llm(temperature=0)


def _task_tool_schema(subagents: list[str]) -> dict[str, Any]:
    return {
        "name": "task",
        "description": (
            "Launch a subagent to handle a task. Available types: "
            + ", ".join(subagents)
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "description": {"type": "string"},
                "subagent_type": {"type": "string", "enum": subagents},
            },
            "required": ["description", "subagent_type"],
        },
    }


def run_m2(args: argparse.Namespace, questions: dict[str, Any]) -> int:
    """Router-only probe: one model call per variant, no sub-agent execution."""
    from langchain_core.messages import HumanMessage, SystemMessage

    from src.agents.prompts.orchestrator import ORCHESTRATOR_PROMPT
    from src.config import get_settings
    from src.services import cost_ledger

    base = questions.get("main", [])[: args.base]
    if not base:
        raise SystemExit("no main questions for m2")
    subagents = [
        "company-analysis",
        "comparison",
        "portfolio",
        "news-sentiment",
        "doc-insight",
    ]
    schema = _task_tool_schema(subagents)
    model = _router_model().bind_tools([schema])
    # A fixed id keeps the router probe independent of Postgres; the
    # orchestrator only reads it as context.
    user_id = UUID("00000000-0000-0000-0000-000000000001")
    model_name = get_settings().get_llm_model()

    run_dir = _run_dir(args.run_id)
    _write_json(
        run_dir / "manifest.json",
        build_manifest("m2", args.run_id, args.questions, questions, {
            "base_questions": len(base),
            "variants": list(variants(base[0]).keys()),
            "note": "router-only probe; the task tool is bound but not executed",
        }),
    )
    turns_path = run_dir / "turns.jsonl"

    for position, question in enumerate(base, start=1):
        rendered = variants(question)
        for variant_name, text in rendered.items():
            context = (
                f"user_id={user_id}, upload_id=none, expertise_level=intermediate"
            )
            messages = [
                SystemMessage(content=ORCHESTRATOR_PROMPT),
                HumanMessage(content=f"{text}\n\n[Context: {context}]"),
            ]
            try:
                cost_ledger.check_budget(args.budget, next_usd=args.estimate)
            except cost_ledger.BudgetExceeded as exc:
                print(f"STOP: {exc}")
                _write_json(run_dir / "summary.json", {
                    "run_id": args.run_id,
                    "suite": "m2",
                    "stopped": str(exc),
                    "finished_at": _utc_now(),
                })
                return 0
            try:
                response = model.invoke(messages)
                tool_calls = getattr(response, "tool_calls", None) or []
                route = "direct"
                for call in tool_calls:
                    if call.get("name") == "task":
                        route = (call.get("args") or {}).get(
                            "subagent_type", "task"
                        )
                        break
                usage = getattr(response, "usage_metadata", None) or {}
                error = None
            except Exception as exc:
                route = None
                usage = {}
                error = f"{type(exc).__name__}: {exc}"

            input_tokens = int(usage.get("input_tokens") or 0)
            output_tokens = int(usage.get("output_tokens") or 0)
            usd = 0.0
            if input_tokens or output_tokens:
                try:
                    usd = cost_ledger.chat_cost(
                        model_name, input_tokens, output_tokens
                    )
                except KeyError:
                    usd = 0.0
                cost_ledger.append({
                    "kind": "chat",
                    "stage": "m2",
                    "model": model_name,
                    "input_tokens": input_tokens,
                    "output_tokens": output_tokens,
                    "usd": usd,
                    "question_id": question.get("question_id"),
                })

            _append_jsonl(turns_path, {
                "run_id": args.run_id,
                "suite": "m2",
                "question_id": question.get("question_id"),
                "variant": variant_name,
                "question": text,
                "route": route,
                "tokens_in": input_tokens,
                "tokens_out": output_tokens,
                "cost_usd": round(usd, 6),
                "error": error,
                "timestamp": _utc_now(),
            })
            print(
                f"[{position}/{len(base)}] {question.get('question_id')} "
                f"{variant_name}: {route}"
            )

    _write_json(run_dir / "summary.json", {
        "run_id": args.run_id,
        "suite": "m2",
        "base_questions": len(base),
        "variants": 5,
        "finished_at": _utc_now(),
    })
    return 0


def run_m2_probe(args: argparse.Namespace) -> int:
    """Route-selection probe: one router call per labelled prompt.

    ``m2`` measures stability within a route: the same question, five ways, all
    routed to ``company-analysis``. This probe asks a different question —
    can the router select each specialist route at all? Each prompt carries an
    ``expected_route`` written down before the call, so the result is a
    route-selection accuracy, not a stability count.

    The schema is built from ``get_all_subagents()``, which is the six-route
    set the running system exposes. The recorded ``m2-01`` harness hard-coded
    five routes and omitted ``thematic``; that run is left as it was.
    """
    from langchain_core.messages import HumanMessage, SystemMessage

    from src.agents.prompts.orchestrator import ORCHESTRATOR_PROMPT
    from src.agents.subagents import get_all_subagents
    from src.config import get_settings
    from src.services import cost_ledger

    path = Path(args.probe_questions)
    if not path.exists():
        raise SystemExit(f"no probe questions at {path}")
    payload = json.loads(path.read_text())
    prompts = payload.get("prompts") if isinstance(payload, dict) else payload
    if not prompts:
        raise SystemExit(f"no prompts in {path}")

    subagents = [
        spec["name"] for spec in get_all_subagents(include_doc_insight=True)
    ]
    schema = _task_tool_schema(subagents)
    model = _router_model().bind_tools([schema])
    user_id = UUID("00000000-0000-0000-0000-000000000001")
    model_name = get_settings().get_llm_model()

    run_dir = _run_dir(args.run_id)
    _write_json(
        run_dir / "manifest.json",
        build_manifest("m2", args.run_id, path, payload, {
            "probe": str(path),
            "prompt_count": len(prompts),
            "routes": subagents,
            "note": "route-selection probe; one router call per prompt",
        }),
    )
    turns_path = run_dir / "turns.jsonl"

    correct = 0
    per_route: dict[str, dict[str, int]] = {}
    for position, item in enumerate(prompts, start=1):
        text = item["question"]
        expected = item["expected_route"]
        context = (
            f"user_id={user_id}, upload_id=none, expertise_level=intermediate"
        )
        messages = [
            SystemMessage(content=ORCHESTRATOR_PROMPT),
            HumanMessage(content=f"{text}\n\n[Context: {context}]"),
        ]
        try:
            cost_ledger.check_budget(args.budget, next_usd=args.estimate)
        except cost_ledger.BudgetExceeded as exc:
            print(f"STOP: {exc}")
            _write_json(run_dir / "summary.json", {
                "run_id": args.run_id,
                "suite": "m2",
                "stopped": str(exc),
                "finished_at": _utc_now(),
            })
            return 0
        try:
            response = model.invoke(messages)
            tool_calls = getattr(response, "tool_calls", None) or []
            route = "direct"
            for call in tool_calls:
                if call.get("name") == "task":
                    route = (call.get("args") or {}).get(
                        "subagent_type", "task"
                    )
                    break
            usage = getattr(response, "usage_metadata", None) or {}
            error = None
        except Exception as exc:
            route = None
            usage = {}
            error = f"{type(exc).__name__}: {exc}"

        input_tokens = int(usage.get("input_tokens") or 0)
        output_tokens = int(usage.get("output_tokens") or 0)
        usd = 0.0
        if input_tokens or output_tokens:
            try:
                usd = cost_ledger.chat_cost(
                    model_name, input_tokens, output_tokens
                )
            except KeyError:
                usd = 0.0
            cost_ledger.append({
                "kind": "chat",
                "stage": "m2",
                "model": model_name,
                "input_tokens": input_tokens,
                "output_tokens": output_tokens,
                "usd": usd,
                "question_id": item.get("probe_id"),
            })

        agreement = route == expected
        correct += int(agreement)
        bucket = per_route.setdefault(expected, {"n": 0, "correct": 0})
        bucket["n"] += 1
        bucket["correct"] += int(agreement)

        _append_jsonl(turns_path, {
            "run_id": args.run_id,
            "suite": "m2",
            "probe_id": item.get("probe_id"),
            "question": text,
            "expected_route": expected,
            "route": route,
            "agreement": agreement,
            "tokens_in": input_tokens,
            "tokens_out": output_tokens,
            "cost_usd": round(usd, 6),
            "error": error,
            "timestamp": _utc_now(),
        })
        print(
            f"[{position}/{len(prompts)}] {item.get('probe_id')} "
            f"expected={expected} got={route} "
            f"{'OK' if agreement else 'MISS'}"
        )

    summary = {
        "run_id": args.run_id,
        "suite": "m2",
        "mode": "probe",
        "prompt_count": len(prompts),
        "correct": correct,
        "accuracy": round(correct / len(prompts), 4),
        "per_route": per_route,
        "finished_at": _utc_now(),
    }
    _write_json(run_dir / "summary.json", summary)
    print(json.dumps(summary, indent=2))
    return 0


def run_m4(args: argparse.Namespace, questions: dict[str, Any]) -> int:
    """Fault injection: detected, silent, or a wrong answer."""
    import tempfile
    from uuid import uuid4

    run_dir = _run_dir(args.run_id)
    _write_json(
        run_dir / "manifest.json",
        build_manifest("m4", args.run_id, args.questions, questions, {
            "note": "in-process fault checks; no chat model call unless stated",
        }),
    )
    turns_path = run_dir / "turns.jsonl"
    checks: list[dict[str, Any]] = []

    def add(fault: str, detected: bool, detail: str, silent: bool = False,
            wrong: bool = False, error: Optional[str] = None) -> None:
        checks.append({
            "fault": fault,
            "detected": detected,
            "silent": silent,
            "wrong": wrong,
            "detail": detail,
            "error": error,
        })

    # 1. Unknown ticker.
    try:
        from src.agents.tools._utils import resolve_company_id
        from src.db.database import SessionLocal

        db = SessionLocal()
        try:
            resolve_company_id("NOT_A_REAL_TICKER", db)
            add("unknown_ticker", False, "resolved a non-existent ticker", wrong=True)
        finally:
            db.close()
    except ValueError as exc:
        add("unknown_ticker", True, str(exc))
    except Exception as exc:
        add("unknown_ticker", False, "unexpected error", error=str(exc))

    # 2. Malformed company id.
    try:
        from src.agents.tools.vector_search import search_filings

        result = search_filings.invoke({"company_id": "not-a-uuid", "query": "revenue"})
        add("bad_uuid", bool(result and "error" in result[0]), str(result)[:200])
    except Exception as exc:
        add("bad_uuid", True, "tool rejected the argument", error=str(exc))

    # 3. Missing file.
    try:
        from src.etl.transform_task import ETLTransformTask

        result = ETLTransformTask().process_filing(
            str(ROOT / "does-not-exist.pdf"),
            company_id=str(uuid4()), filing_id=str(uuid4()),
            company="X", filing_type="annual_report", year=2026,
        )
        add("missing_file", not result.get("chunks"), "returned no chunks")
    except Exception as exc:
        add("missing_file", True, "raised", error=str(exc))

    # 4. Corrupt PDF.
    try:
        from src.etl.document_processor import DocumentProcessor

        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as handle:
            handle.write(b"not a pdf at all")
            corrupt = handle.name
        document = DocumentProcessor().process_document(corrupt)
        Path(corrupt).unlink(missing_ok=True)
        add("corrupt_pdf", not (document or {}).get("text"), "returned no text")
    except Exception as exc:
        add("corrupt_pdf", True, "raised", error=str(exc))

    # 5. Embedding provider failure.
    try:
        from src.etl.embedding_generator import EmbeddingGenerator

        generator = EmbeddingGenerator(model_name="missing", expected_dim=4)
        generator.generate_embeddings = lambda _texts, progress=None: []
        try:
            generator.generate_document_embeddings([{"text": "x"}])
            add("embedding_failure", False, "returned chunks without vectors", silent=True)
        except Exception as exc:
            add("embedding_failure", True, str(exc))
    except Exception as exc:
        add("embedding_failure", False, "unexpected error", error=str(exc))

    # 6. Company with no indexed filing.
    try:
        from src.services.vector_service import VectorService

        hits = VectorService().search_company_filings(uuid4(), "revenue")
        add("no_filing", False, f"returned {len(hits)} hits (empty is correct)", silent=False)
    except Exception as exc:
        add("no_filing", True, "raised", error=str(exc))

    for check in checks:
        _append_jsonl(turns_path, {"run_id": args.run_id, "suite": "m4", **check})
        print(check)

    _write_json(run_dir / "summary.json", {
        "run_id": args.run_id,
        "suite": "m4",
        "checks": len(checks),
        "detected": sum(1 for check in checks if check["detected"]),
        "finished_at": _utc_now(),
    })
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("suite", choices=["m1", "n1", "m2", "m3", "m4"])
    parser.add_argument("--run-id", default=None)
    parser.add_argument("--questions", type=Path, default=DEFAULT_QUESTIONS)
    parser.add_argument("--api", default=DEFAULT_API)
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--budget", type=float, default=2.50)
    parser.add_argument("--warn-at", type=float, default=1.50)
    parser.add_argument(
        "--estimate",
        type=float,
        default=0.01,
        help="conservative per-turn estimate used for the pre-call budget check",
    )
    parser.add_argument("--timeout", type=float, default=300.0)
    parser.add_argument("--warmup", type=int, default=5)
    parser.add_argument("--agent", default=None)
    parser.add_argument("--base", type=int, default=30)
    parser.add_argument("--k", type=int, default=10)
    parser.add_argument(
        "--only-suite",
        choices=["main", "control", "abstention"],
        default=None,
        help="m1/n1 only: run just this suite; pair with --warmup 0",
    )
    parser.add_argument(
        "--only-ids",
        type=lambda value: {part.strip() for part in value.split(",") if part.strip()},
        default=None,
        help="m1/n1 only: run just these comma-separated question ids",
    )
    parser.add_argument(
        "--prompt-variant",
        choices=["current", "strict", "weak"],
        default="current",
        help="abstention-prompt variant sent to the API",
    )
    parser.add_argument(
        "--probe",
        action="store_true",
        help="m2 only: run the labelled route-selection probe",
    )
    parser.add_argument(
        "--probe-questions",
        type=Path,
        default=DEFAULT_PROBE_QUESTIONS,
        help="JSON with probe_id, question and expected_route",
    )
    args = parser.parse_args()

    args.run_id = args.run_id or (
        f"{args.suite}-{datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')}"
    )
    if args.agent is None:
        args.agent = "single" if args.suite == "n1" else "multi"

    questions = _load_questions(args.questions)

    if args.suite in {"m1", "n1"}:
        return run_m1(args, questions)
    if args.suite == "m3":
        return run_m3(args, questions)
    if args.suite == "m2":
        if args.probe:
            return run_m2_probe(args)
        return run_m2(args, questions)
    return run_m4(args, questions)


if __name__ == "__main__":
    sys.exit(main())
