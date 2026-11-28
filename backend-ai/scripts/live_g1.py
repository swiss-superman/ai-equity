"""Live G1: index one real filing into Qdrant and prove it is idempotent.

Unlike the earlier heredoc, this ties the chunks to a real company row and a
real filing row, so the vectors are actually retrievable by /chat/query.

Requires Postgres, Qdrant, and Ollama. Usage:

    python scripts/live_g1.py --ticker RELIANCE \
        --file uploads/filings/reliance_annual_report_e2e.txt

    # page-number check on any multi-page PDF
    python scripts/live_g1.py --ticker TCS --file /data/research/Minerva.pdf \
        --filing-type annual_report --year 2026 --no-enrich
"""

import argparse
import hashlib
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.db.database import SessionLocal
from src.db.models import Company, Filing
from src.demo_corpus import DEMO_FISCAL_YEAR
from src.etl.load_task import ETLLoadTask
from src.etl.transform_task import ETLTransformTask

COLLECTION = ETLLoadTask.COLLECTION_NAME


def _company(db, ticker):
    return (
        db.query(Company)
        .filter(Company.ticker_nse.ilike(ticker))
        .first()
    )


def _filing(db, company_id, digest):
    return (
        db.query(Filing)
        .filter(Filing.company_id == company_id, Filing.document_hash == digest)
        .first()
    )


def _count(client):
    """Point count, treating a missing collection as empty.

    The first run after dropping the collection would otherwise 404 before
    the loader has had a chance to create it.
    """
    try:
        return client.count(collection_name=COLLECTION, exact=True).count
    except Exception as exc:
        message = str(exc)
        if "doesn't exist" in message or "Not found" in message:
            return 0
        raise


def _retrieval_sources(company_id, filing_type: str, limit: int = 5):
    """What ``/chat/query`` would return as ``sources`` for this filing.

    The API records the hits from the agent's ``search_filings`` call. This
    calls the same service directly, so G1 can show the citation list without
    starting uvicorn or spending a model call. A filing that indexed correctly
    must be retrievable; zero hits here means the agent would cite nothing.
    """
    from src.services.vector_service import VectorService

    return VectorService().search_company_filings(
        company_id=company_id,
        query="revenue growth and key financial performance",
        filing_types=[filing_type],
        limit=limit,
    )


def _delete_company_points(client, company_id) -> int:
    """Delete every indexed point for one company. Returns how many were removed.

    Editing a filing changes its sha256, so the next run creates a *new*
    Filing row and new deterministic point ids. The old points would stay
    behind and be retrieved alongside the new ones. ``--replace`` clears them
    first; it is company-wide, so it also removes that company's other filings.
    """
    from qdrant_client.models import (
        FieldCondition,
        Filter,
        FilterSelector,
        MatchValue,
    )

    before = _count(client)
    client.delete(
        collection_name=COLLECTION,
        points_selector=FilterSelector(
            filter=Filter(
                must=[
                    FieldCondition(
                        key="company_id",
                        match=MatchValue(value=str(company_id)),
                    )
                ]
            )
        ),
    )
    return before - _count(client)


def _resolve_year(year):
    """The filing year to store.

    A fixed demo year keeps re-runs reproducible; ``date.today().year - 1``
    meant the same file produced different metadata every January.
    """
    return year or DEMO_FISCAL_YEAR


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--file", required=True, help="path to the filing")
    parser.add_argument("--ticker", required=True, help="NSE ticker, e.g. RELIANCE")
    parser.add_argument("--filing-type", default="annual_report")
    parser.add_argument("--year", type=int, default=None)
    parser.add_argument(
        "--no-enrich",
        action="store_true",
        help="skip the LLM enrichment step (faster, no chat model needed)",
    )
    parser.add_argument(
        "--replace",
        action="store_true",
        help=(
            "delete this company's existing indexed points first; use after "
            "editing a filing, which produces a new filing row and new ids"
        ),
    )
    args = parser.parse_args()

    path = Path(args.file)
    if not path.exists():
        print(f"ERROR: file not found: {path}")
        return 1

    db = SessionLocal()
    try:
        company = _company(db, args.ticker)
        if company is None:
            tickers = [t for (t,) in db.query(Company.ticker_nse).all()]
            print(f"ERROR: no company with ticker {args.ticker!r}")
            print("available:", ", ".join(sorted(t for t in tickers if t)))
            return 1

        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        filing = _filing(db, company.id, digest)
        # Fixed demo year, not ``today.year - 1``: the same file must produce
        # the same metadata whenever it is indexed. Pass --year for real
        # filings from another period.
        year = _resolve_year(args.year)

        if filing is None:
            filing = Filing(
                company_id=company.id,
                filing_type=args.filing_type,
                title=path.name,
                filing_date=date(year, 3, 31),
                raw_uri=str(path.resolve()),
                document_hash=digest,
                status="pending",
            )
            db.add(filing)
            db.flush()
        else:
            filing.raw_uri = str(path.resolve())

        # Persist before touching Qdrant. A crash after this point must not roll
        # the filing row back while its points are already indexed.
        db.commit()
        db.refresh(filing)

        metadata = {
            "company_id": str(company.id),
            "company": company.name,
            "filing_id": str(filing.id),
            "filing_type": args.filing_type,
            "filing_date": filing.filing_date.isoformat(),
            "year": year,
        }

        task = ETLTransformTask()
        if args.no_enrich:
            task.enricher.enrich_filing = lambda _text, _meta: {
                "timeline_summary": "",
                "red_flags": [],
                "metrics": {},
            }

        print(f"company  : {company.name} ({company.ticker_nse}) {company.id}")
        print(f"filing   : {filing.id}")
        print(f"file     : {path}  ({path.stat().st_size} bytes)")

        result = task.process_filing(str(path), **metadata)
        chunks = result.get("chunks", [])

        if not chunks:
            print("ERROR: no chunks produced")
            return 1

        embedded = sum(1 for c in chunks if c.get("embedding"))
        pages = sorted({
            c.get("page_number") for c in chunks if c.get("page_number") is not None
        })
        sections = sorted({c.get("section", "") for c in chunks})
        spans = sum(
            1 for c in chunks
            if c.get("page_end") is not None
            and c.get("page_end") != c.get("page_number")
        )

        print(f"chunks   : {len(chunks)}")
        print(f"embedded : {embedded}")
        print(f"pages    : {pages[:3]}...{pages[-3:]} ({len(pages)} distinct)")
        print(f"spans    : {spans} chunk(s) cross a page boundary")
        print(f"sections : {sections[:6]}")

        if embedded != len(chunks):
            print("ERROR: some chunks have no embedding")
            return 1

        loader = ETLLoadTask()
        # Create the collection (and its payload indexes) before counting;
        # after a drop, count() on a missing collection returns 404.
        loader._ensure_collection(vector_size=len(chunks[0]["embedding"]))
        client = loader._get_qdrant()

        if args.replace:
            removed = _delete_company_points(client, company.id)
            print(f"replaced : removed {removed} old point(s) for {company.id}")

        before = _count(client)

        loaded = loader.load_chunks(chunks)
        after_first = _count(client)
        loaded_again = loader.load_chunks(chunks)
        after_second = _count(client)

        print(f"points   : before={before} after={after_first} "
              f"after_second={after_second}")
        print(f"loaded   : {loaded} then {loaded_again}")

        schema = client.get_collection(COLLECTION).payload_schema
        print(f"indexed  : {sorted(schema)}")

        sample, _ = client.scroll(COLLECTION, limit=1, with_payload=True)
        if sample:
            payload = sample[0].payload
            print("sample   :", {
                k: payload.get(k)
                for k in (
                    "company", "filing_type", "section",
                    "page_number", "page_end", "year", "has_red_flag",
                )
            })

        # The `sources` list /chat/query returns. G1 never ran the chat
        # pipeline, which is why this section was missing before.
        sources = _retrieval_sources(company.id, args.filing_type)
        print(f"sources  : {len(sources)}")
        for source in sources:
            score = source.get("score")
            score_text = f"{score:.4f}" if score is not None else "n/a"
            print(
                f"  score {score_text} | page {source.get('page_number')} | "
                f"{source.get('section')} | {(source.get('text') or '')[:70]}"
            )
        if not sources:
            print("WARN: retrieval returned no sources; /chat/query would cite nothing")

        ok = True
        if after_first != after_second:
            print("FAIL: second load changed the point count")
            ok = False

        delta = after_first - before
        # A fresh collection grows by len(chunks); re-indexing the same filing
        # overwrites in place and grows by 0. Anything else means id churn.
        if delta not in (0, len(chunks)):
            print(f"WARN: expected the count to grow by 0 or {len(chunks)}, "
                  f"got {delta}")
        if not pages:
            print("WARN: no page_number in payloads "
                  "(use a PDF to exercise page provenance)")
        if not schema:
            print("WARN: no payload indexes reported")

        filing.status = "processed"
        meta = dict(filing.metadata_ or {})
        meta["timeline_summary"] = result.get("enrichment", {}).get(
            "timeline_summary", ""
        )
        meta["red_flags"] = result.get("enrichment", {}).get("red_flags", [])
        filing.metadata_ = meta
        db.commit()

        print("G1 LIVE PASS" if ok else "G1 LIVE FAIL")
        return 0 if ok else 1
    finally:
        db.close()


if __name__ == "__main__":
    sys.exit(main())
