"""Index the NSE annual-report corpus into Qdrant.

The manifest (``research/corpus_manifest.json``) is the single source of which
files belong to the study. This script upserts the company and filing rows,
runs the existing extraction/chunking/embedding pipeline with LLM enrichment
disabled, and loads the vectors. Re-running is safe: point ids are
deterministic, and a filing already indexed with the current embedding model
and dimension is skipped.

Usage:
    python scripts/index_corpus.py --dry-run
    python scripts/index_corpus.py --only HINDUNILVR:FY2025
    python scripts/index_corpus.py --only HINDUNILVR
    python scripts/index_corpus.py --recreate          # after changing model
    python scripts/index_corpus.py --replace --only IDEA:FY2026
    python scripts/index_corpus.py --force             # re-embed everything

Requires Postgres, Qdrant, and the configured embedding provider. The owner
runs this on the host; the sandbox has no route to those services.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from datetime import date
from pathlib import Path
from typing import Any, Optional

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import func

from src.config import get_settings
from src.db.database import SessionLocal
from src.db.models import Company, Filing
from src.etl.load_task import ETLLoadTask
from src.etl.transform_task import ETLTransformTask
from src.services import cost_ledger
from src.utils.time import utcnow_iso

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_MANIFEST = ROOT / "research" / "corpus_manifest.json"
COLLECTION = ETLLoadTask.COLLECTION_NAME
FILING_TYPE = "annual_report"


def _load_manifest(path: Path) -> dict[str, Any]:
    if not path.exists():
        raise SystemExit(
            f"manifest not found: {path}\n"
            "run: python scripts/build_corpus_manifest.py"
        )
    return json.loads(path.read_text())


def _parse_only(values: Optional[list[str]]) -> list[tuple[str, Optional[int]]]:
    """``--only HINDUNILVR:FY2025,IDEA`` -> [("HINDUNILVR", 2025), ("IDEA", None)]."""
    specs: list[tuple[str, Optional[int]]] = []
    for value in values or []:
        for part in value.split(","):
            part = part.strip().upper()
            if not part:
                continue
            if ":" in part:
                ticker, fiscal = part.split(":", 1)
                fiscal = fiscal.strip().upper().removeprefix("FY")
                if not fiscal.isdigit():
                    raise SystemExit(f"cannot parse fiscal year in --only {part!r}")
                specs.append((ticker.strip(), int(fiscal)))
            else:
                specs.append((part, None))
    return specs


def _selected(filing: dict[str, Any], specs: list[tuple[str, Optional[int]]]) -> bool:
    if not specs:
        return True
    return any(
        filing["ticker"] == ticker
        and (fiscal is None or filing["fiscal_year"] == fiscal)
        for ticker, fiscal in specs
    )


def _upsert_company(db, ticker: str, info: dict[str, Any]) -> Company:
    """Create the company row if it is missing; never overwrite curated data."""
    company = (
        db.query(Company)
        .filter(func.lower(Company.ticker_nse) == ticker.lower())
        .first()
    )
    if company is None:
        company = Company(
            name=info["name"],
            ticker_nse=ticker,
            sector=info.get("sector"),
            industry=info.get("industry"),
            country="IND",
            listing_status="active",
        )
        db.add(company)
        db.flush()
        print(f"  + company {ticker} ({company.id})")
        return company

    changed = False
    for field in ("name", "sector", "industry"):
        if not getattr(company, field) and info.get(field):
            setattr(company, field, info[field])
            changed = True
    if changed:
        db.flush()
    return company


def _upsert_filing(
    db, company: Company, filing: dict[str, Any], digest: str, path: Path
) -> Filing:
    row = db.query(Filing).filter(Filing.document_hash == digest).first()
    period_end = date(filing["fiscal_year"], 3, 31)
    period_start = date(filing["fiscal_year"] - 1, 4, 1)

    if row is None:
        row = Filing(
            company_id=company.id,
            filing_type=FILING_TYPE,
            title=filing["file"],
            filing_date=period_end,
            period_start=period_start,
            period_end=period_end,
            source_url=filing.get("source_url"),
            raw_uri=str(path.resolve()),
            document_hash=digest,
            status="pending",
        )
        db.add(row)
        db.flush()
    else:
        row.company_id = company.id
        row.raw_uri = str(path.resolve())
        row.filing_type = FILING_TYPE
        row.period_start = period_start
        row.period_end = period_end

    metadata = dict(row.metadata_ or {})
    metadata.update({
        "ticker": filing["ticker"],
        "sector": filing.get("sector"),
        "fiscal_year": filing["fiscal_year"],
        "fiscal_year_label": filing["fiscal_year_label"],
        "period": filing["period"],
        "source": filing.get("source"),
        "corpus_sha256": digest,
    })
    row.metadata_ = metadata
    db.commit()
    db.refresh(row)
    return row


def _count(client, *, filing_id: Optional[str] = None) -> int:
    from qdrant_client.models import FieldCondition, Filter, MatchValue

    count_filter = None
    if filing_id is not None:
        count_filter = Filter(
            must=[
                FieldCondition(
                    key="filing_id", match=MatchValue(value=str(filing_id))
                )
            ]
        )
    try:
        return client.count(
            collection_name=COLLECTION, count_filter=count_filter, exact=True
        ).count
    except Exception as exc:
        message = str(exc)
        if "doesn't exist" in message or "Not found" in message:
            return 0
        raise


def _delete_filing_points(client, filing_id) -> int:
    from qdrant_client.models import (
        FieldCondition,
        Filter,
        FilterSelector,
        MatchValue,
    )

    before = _count(client, filing_id=str(filing_id))
    client.delete(
        collection_name=COLLECTION,
        points_selector=FilterSelector(
            filter=Filter(
                must=[
                    FieldCondition(
                        key="filing_id", match=MatchValue(value=str(filing_id))
                    )
                ]
            )
        ),
    )
    return before - _count(client, filing_id=str(filing_id))


def _already_indexed(row: Filing, client, model: str, dim: int) -> bool:
    """A filing is done only if its row and its points agree.

    After ``--recreate`` the rows still say "processed" while the collection is
    empty; counting the points is what distinguishes the two.
    """
    metadata = row.metadata_ or {}
    if row.status != "processed":
        return False
    if metadata.get("embedding_model") != model:
        return False
    if metadata.get("embedding_dim") != dim:
        return False
    expected = int(metadata.get("chunk_count") or 0)
    if expected <= 0:
        return False
    return _count(client, filing_id=str(row.id)) == expected


def _progress_printer(label: str):
    state = {"last": 0}

    def report(done: int, total: int) -> None:
        if done == total or done - state["last"] >= 128:
            state["last"] = done
            print(f"\r    embedding {done}/{total} chunks", end="", flush=True)

    return report


def _disable_enrichment(task: ETLTransformTask) -> None:
    """Indexing must not make chat-model calls.

    Enrichment adds a timeline summary and red flags per filing. Those are
    useful in the product, but for the experiment the filing text is the only
    answer path, and an LLM pass at index time would be unmeasured spend.
    """
    task.enricher.enrich_filing = lambda _text, _meta: {
        "timeline_summary": "",
        "red_flags": [],
        "metrics": {},
    }


def _index_one(
    db,
    company: Company,
    filing: dict[str, Any],
    path: Path,
    digest: str,
    client,
    loader: ETLLoadTask,
    task: ETLTransformTask,
    replace: bool,
    model: str,
    dim: int,
) -> dict[str, Any]:
    row = _upsert_filing(db, company, filing, digest, path)

    if replace:
        removed = _delete_filing_points(client, row.id)
        if removed:
            print(f"    replaced: removed {removed} old point(s)")

    metadata = {
        "company_id": str(company.id),
        "company": company.name,
        "filing_id": str(row.id),
        "filing_type": FILING_TYPE,
        "filing_date": row.filing_date.isoformat(),
        "year": filing["fiscal_year"],
        "ticker": filing["ticker"],
        "sector": filing.get("sector"),
    }

    started = time.monotonic()
    result = task.process_filing(str(path), **metadata)
    chunks = result.get("chunks", [])
    if not chunks:
        raise RuntimeError("no chunks produced (extraction or cleaning failed)")

    embedded = sum(1 for chunk in chunks if chunk.get("embedding"))
    if embedded != len(chunks):
        raise RuntimeError(f"{len(chunks) - embedded} chunk(s) have no embedding")

    texts = [chunk["text"] for chunk in chunks]
    tokens = cost_ledger.estimate_embedding_tokens(texts)
    usd = cost_ledger.embedding_cost(model, tokens)

    before = _count(client, filing_id=str(row.id))
    loaded = loader.load_chunks(chunks)
    after = _count(client, filing_id=str(row.id))

    pages = sorted({
        chunk.get("page_number")
        for chunk in chunks
        if chunk.get("page_number") is not None
    })
    elapsed = time.monotonic() - started

    row.status = "processed"
    row.error_message = None
    metadata_row = dict(row.metadata_ or {})
    metadata_row.update({
        "chunk_count": len(chunks),
        "embedding_model": model,
        "embedding_dim": dim,
        "indexed_at": utcnow_iso(),
        "pages_indexed": len(pages),
    })
    row.metadata_ = metadata_row
    db.commit()

    entry = cost_ledger.append({
        "kind": "embedding",
        "stage": "index_corpus",
        "ticker": filing["ticker"],
        "fiscal_year": filing["fiscal_year"],
        "file": filing["file"],
        "model": model,
        "tokens": tokens,
        "tokens_estimated": True,
        "usd": usd,
    })

    return {
        "chunks": len(chunks),
        "pages": len(pages),
        "points_before": before,
        "points_after": after,
        "loaded": loaded,
        "seconds": elapsed,
        "tokens": tokens,
        "usd": usd,
        "ledger_at": entry["at"],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument(
        "--only",
        action="append",
        metavar="TICKER[:FY]",
        help="index only these filings (repeatable, comma-separated)",
    )
    parser.add_argument(
        "--recreate",
        action="store_true",
        help="drop and recreate the collection; use after changing the model",
    )
    parser.add_argument(
        "--replace",
        action="store_true",
        help="delete each filing's existing points before indexing it",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="re-index even when the filing is already complete",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="print what would be indexed and exit without touching anything",
    )
    parser.add_argument("--batch-size", type=int, default=64)
    parser.add_argument(
        "--budget",
        type=float,
        default=2.50,
        help="hard stop if the ledger total crosses this many USD",
    )
    parser.add_argument(
        "--warn-at",
        type=float,
        default=1.50,
        help="print a warning when the ledger total crosses this many USD",
    )
    args = parser.parse_args()

    settings = get_settings()
    model = settings.embedding_model
    dim = settings.embedding_dim
    manifest = _load_manifest(args.manifest)
    specs = _parse_only(args.only)
    filings = [
        filing for filing in manifest["filings"] if _selected(filing, specs)
    ]

    if not filings:
        print("no filings match --only", specs)
        return 1

    print(
        f"corpus : {len(filings)} filing(s), "
        f"{sum(filing['pages'] for filing in filings)} pages"
    )
    print(f"model  : {model} ({dim}-d), batches of {args.batch_size}")

    spend = cost_ledger.total()
    print(f"ledger : ${spend['usd']:.4f} across {spend['entries']} entr(ies)")

    if args.dry_run:
        for filing in filings:
            path = ROOT / filing["path"]
            print(
                f"  {filing['ticker']:12s} {filing['fiscal_year_label']} "
                f"{filing['pages']:4d} pages  {path.name}"
                + ("" if path.exists() else "  [MISSING]")
            )
        return 0

    loader = ETLLoadTask()
    client = loader._get_qdrant()

    if args.recreate:
        try:
            client.delete_collection(COLLECTION)
            print(f"recreated: dropped {COLLECTION}")
        except Exception as exc:
            if "doesn't exist" not in str(exc) and "Not found" not in str(exc):
                raise
            print(f"recreated: {COLLECTION} did not exist")
        loader._ensure_collection(vector_size=dim)
        print(f"recreated: {COLLECTION} at {dim}-d")

    loader._ensure_collection(vector_size=dim)

    db = SessionLocal()
    indexed = skipped = failed = 0
    run_started = time.monotonic()
    try:
        for position, filing in enumerate(filings, start=1):
            ticker = filing["ticker"]
            label = f"{ticker} {filing['fiscal_year_label']}"
            path = ROOT / filing["path"]
            prefix = f"[{position}/{len(filings)}] {label}"

            if not path.exists():
                print(f"{prefix}: MISSING {path}")
                failed += 1
                continue

            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            if digest != filing["sha256"]:
                print(
                    f"{prefix}: file changed since the manifest was built "
                    f"({digest[:12]} != {filing['sha256'][:12]}); rebuild it"
                )
                failed += 1
                continue

            company = _upsert_company(
                db, ticker, manifest["companies"][ticker]
            )
            existing = (
                db.query(Filing)
                .filter(Filing.document_hash == digest)
                .first()
            )
            if (
                existing is not None
                and not args.force
                and not args.replace
                and _already_indexed(existing, client, model, dim)
            ):
                meta = existing.metadata_ or {}
                print(
                    f"{prefix}: skip ({meta.get('chunk_count')} chunks already "
                    f"indexed)"
                )
                skipped += 1
                continue

            print(f"{prefix}: {filing['pages']} pages, {path.name}")
            task = ETLTransformTask()
            _disable_enrichment(task)
            task.embedding_generator.batch_size = args.batch_size

            # process_filing embeds inline; wrap the generator so progress is
            # visible without changing the pipeline's contract.
            original = task.embedding_generator.generate_document_embeddings

            def _with_progress(chunks, progress=None, _original=original, _label=label):
                return _original(chunks, progress=_progress_printer(_label))

            task.embedding_generator.generate_document_embeddings = _with_progress

            try:
                stats = _index_one(
                    db, company, filing, path, digest, client, loader, task,
                    args.replace, model, dim,
                )
            except Exception as exc:
                db.rollback()
                print(f"\n{prefix}: FAILED {type(exc).__name__}: {exc}")
                failed += 1
                continue

            print(
                f"\r{prefix}: {stats['chunks']} chunks over "
                f"{stats['pages']} pages, points {stats['points_before']} -> "
                f"{stats['points_after']}, {stats['seconds']:.1f}s, "
                f"${stats['usd']:.4f}"
            )
            indexed += 1

            running = cost_ledger.total()["usd"]
            print(f"    ledger total: ${running:.4f}")
            if running >= args.budget:
                print(
                    f"STOP: ledger ${running:.2f} reached the "
                    f"${args.budget:.2f} ceiling"
                )
                break
            if running >= args.warn_at:
                print(f"WARN: ledger ${running:.2f} crossed ${args.warn_at:.2f}")
    finally:
        db.close()

    elapsed = time.monotonic() - run_started
    print(
        f"\nindexed {indexed}, skipped {skipped}, failed {failed} "
        f"in {elapsed / 60:.1f} min"
    )
    print(f"ledger total: ${cost_ledger.total()['usd']:.4f}")
    print(f"collection : {COLLECTION} ({_count(client)} points)")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
