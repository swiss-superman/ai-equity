"""Shared helpers for agent tools."""

import logging
import re
from typing import Any
from uuid import UUID

from sqlalchemy import func, or_
from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

# The model says "UltraTech Cement Ltd" while the row is "UltraTech Cement".
# A suffix left on the query turns a match into a miss, and the FMP fallback
# then registers a second company with no filings.
_SUFFIX_RE = re.compile(
    r"\b(?:ltd|limited|inc|incorporated|corp|corporation|plc|company|co)\b\.?",
    re.IGNORECASE,
)
_EXCHANGE_RE = re.compile(r"\.(?:ns|bo)$", re.IGNORECASE)


def _core_name(value: str) -> str:
    """Drop the corporate suffix and the exchange suffix from a name."""
    text = _EXCHANGE_RE.sub("", (value or "").strip())
    return re.sub(r"\s+", " ", _SUFFIX_RE.sub(" ", text)).strip()


def _normalised(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", _core_name(value).lower()).strip()


def _filing_count(db: Session, company: Any) -> int:
    from src.db.models import Filing

    return int(
        db.query(func.count(Filing.id))
        .filter(Filing.company_id == company.id)
        .scalar()
        or 0
    )


def _best_candidate(candidates: list[Any], query: str, db: Session) -> Any:
    """Pick the row that actually owns the indexed filings.

    Demo rows and FMP auto-registrations can leave two companies with the same
    name. The one with filings is the one the retriever can search; the other
    answers with quarterly data or nothing. Exact ticker, then exact name, then
    filing count decide.
    """
    wanted = _normalised(query)
    wanted_ticker = _normalised(query.upper())

    def rank(company: Any) -> tuple[int, int, int, int]:
        ticker = _normalised(company.ticker_nse or company.ticker_bse or "")
        exact_ticker = int(bool(ticker) and ticker == wanted_ticker)
        exact_name = int(_normalised(company.name) == wanted)
        count = _filing_count(db, company)
        return (exact_ticker, exact_name, int(count > 0), count)

    return max(candidates, key=rank)


def resolve_company_id(company_id: str, db: Session) -> UUID:
    """Parse *company_id* as a UUID, falling back to a name/ticker lookup
    and FMP auto-registration.

    The LLM sometimes passes a company name or ticker symbol instead of a
    UUID.  This helper keeps every tool resilient to that mismatch.
    """
    try:
        return UUID(company_id)
    except ValueError:
        pass

    from src.db.models import Company

    cleaned = company_id.strip()
    upper = cleaned.upper()
    core = _core_name(cleaned)
    candidates = (
        db.query(Company)
        .filter(
            (Company.name.ilike(f"%{core}%"))
            | (Company.name.ilike(f"%{cleaned}%"))
            | (Company.ticker_nse == upper)
            | (Company.ticker_bse == upper)
        )
        .all()
    )
    if candidates:
        return _best_candidate(candidates, cleaned, db).id

    from src.agents.tools.company_resolver import _search_fmp

    fmp_match = _search_fmp(cleaned)
    if fmp_match:
        ticker = (fmp_match.get("ticker_nse") or fmp_match.get("ticker_bse") or "").upper()
        # Reuse the existing row rather than creating a second company with no
        # filings under the same ticker.
        existing = None
        if ticker:
            existing = (
                db.query(Company)
                .filter(
                    or_(
                        Company.ticker_nse == ticker,
                        Company.ticker_bse == ticker,
                    )
                )
                .first()
            )
        if existing is not None:
            return existing.id

        company = Company(
            name=fmp_match["name"],
            ticker_nse=fmp_match.get("ticker_nse"),
            ticker_bse=fmp_match.get("ticker_bse"),
            listing_status="active",
            country="IND" if fmp_match.get("currency") == "INR" else "USA",
        )
        db.add(company)
        db.commit()
        db.refresh(company)
        logger.info("Auto-registered company '%s' as %s", cleaned, company.id)
        return company.id

    raise ValueError(
        f"Could not resolve '{company_id}' to a known company. "
        "Use the resolve_company tool first to look up the company UUID."
    )
