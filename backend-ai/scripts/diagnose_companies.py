"""Show which company row each benchmark ticker resolves to.

A name like "UltraTech Cement Ltd" can match a demo row with no filings while
the indexed annual report lives under "UltraTech Cement". The resolver now
prefers the row that owns filings, but the duplicate is still worth seeing: it
is the difference between an answer from the annual report and an answer from
a quarterly table.

No LLM call. Run it before a paid suite when a company scores zero:

    python scripts/diagnose_companies.py
    python scripts/diagnose_companies.py --tickers ULTRACEMCO,IDEA
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from sqlalchemy import func, or_

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.agents.tools._utils import _best_candidate, _core_name
from src.db.database import SessionLocal
from src.db.models import Company, Filing

ROOT = Path(__file__).resolve().parents[2]
MANIFEST = ROOT / "research" / "corpus_manifest.json"


def _point_count(client, company_id) -> int | None:
    try:
        from qdrant_client.models import FieldCondition, Filter, MatchValue

        result = client.count(
            collection_name="company_filings",
            count_filter=Filter(
                must=[
                    FieldCondition(
                        key="company_id",
                        match=MatchValue(value=str(company_id)),
                    )
                ]
            ),
            exact=True,
        )
        return int(result.count)
    except Exception as exc:  # noqa: BLE001 - diagnostics should not crash
        return None


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--tickers",
        default="",
        help="Comma-separated tickers; default is every ticker in the manifest",
    )
    args = parser.parse_args()

    manifest = json.loads(MANIFEST.read_text())
    names = {
        ticker: info["name"] for ticker, info in manifest["companies"].items()
    }
    wanted = (
        [ticker.strip().upper() for ticker in args.tickers.split(",") if ticker.strip()]
        if args.tickers
        else sorted(names)
    )

    from src.services.vector_service import VectorService

    service = VectorService()
    client = service._get_client()

    db = SessionLocal()
    try:
        for ticker in wanted:
            name = names.get(ticker, ticker)
            query = f"{name} Ltd"
            rows = (
                db.query(Company)
                .filter(
                    or_(
                        Company.ticker_nse.ilike(f"%{ticker}%"),
                        Company.name.ilike(f"%{_core_name(name)}%"),
                    )
                )
                .all()
            )
            print(f"\n{ticker}  query={query!r}  rows={len(rows)}")
            for company in rows:
                filings = int(
                    db.query(func.count(Filing.id))
                    .filter(Filing.company_id == company.id)
                    .scalar()
                    or 0
                )
                points = _point_count(client, company.id)
                print(
                    f"  {str(company.id):36s} name={company.name!r:32s} "
                    f"nse={company.ticker_nse!r:14s} filings={filings:2d} "
                    f"points={points}"
                )
            if rows:
                chosen = _best_candidate(rows, query, db)
                print(f"  -> resolves to {chosen.id} ({chosen.name!r})")
    finally:
        db.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
