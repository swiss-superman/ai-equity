"""Align the seeded RELIANCE demo rows with the indexed filing.

Two inconsistencies made the same question get two different answers:

* ``scripts/seed_db.py`` seeded RELIANCE with revenue growth 12% and revenue
  12,000 Cr, while ``uploads/filings/reliance_annual_report_e2e.txt`` says
  "grown by 20% to 80,000 Cr".
* The seeded ratio and statement rows were dated ``2025-12-31`` (quarter 4)
  while the indexed filing is dated ``2025-03-31``. The agent read
  ``period_end=2025-12-31`` from the ratio row and reported a "fiscal year
  ending December 31, 2025", mixing two periods in one answer.

``seed_db.py`` skips a database that already has companies, so an existing
install keeps the old rows. This updates only RELIANCE, in place, is safe to
run twice, and clears the Redis entries that would otherwise serve the old
payload for up to six hours.

    python scripts/align_reliance_demo.py --dry-run
    python scripts/align_reliance_demo.py
"""

import argparse
import sys
from datetime import date
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.db.database import SessionLocal
from src.db.models import Company, FinancialRatio, FinancialStatementRaw
from src.demo_corpus import DEMO_FISCAL_YEAR, DEMO_PERIOD_END, DEMO_PERIOD_START
from src.services.cache_service import CacheService

TICKER = "RELIANCE"

# The period the indexed filing belongs to, shared with seed_db.py and
# live_g1.py so the three cannot drift apart.
PERIOD_START = DEMO_PERIOD_START
PERIOD_END = DEMO_PERIOD_END
FISCAL_YEAR = DEMO_FISCAL_YEAR

# The old seed signature. Rows that still carry it are demo rows and may be
# re-dated; anything else is left alone.
LEGACY_PERIOD_END = date(2025, 12, 31)

REVENUE_CR = Decimal("80000")
NET_PROFIT_CR = Decimal("6800")
REVENUE_GROWTH = Decimal("0.20")

LINE_ITEMS = {
    "Revenue": REVENUE_CR,
    "Net Profit": NET_PROFIT_CR,
}


def _looks_seeded(period_end: date, force: bool) -> bool:
    return force or period_end == LEGACY_PERIOD_END


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument(
        "--force",
        action="store_true",
        help="update the latest rows even if they do not carry the old seed period",
    )
    args = parser.parse_args()

    db = SessionLocal()
    try:
        company = db.query(Company).filter(Company.ticker_nse == TICKER).first()
        if company is None:
            print(f"ERROR: {TICKER} is not in the companies table")
            return 1

        print(f"company : {company.name} ({company.ticker_nse}) {company.id}")
        print(f"period  : {PERIOD_START} .. {PERIOD_END} (FY{FISCAL_YEAR})")

        changed = 0

        ratios = (
            db.query(FinancialRatio)
            .filter(FinancialRatio.company_id == company.id)
            .all()
        )
        for ratio in ratios:
            if not _looks_seeded(ratio.period_end, args.force):
                print(f"ratio   : period {ratio.period_end} left alone")
                continue
            print(
                f"ratio   : growth {ratio.revenue_growth_yoy} -> {REVENUE_GROWTH}, "
                f"period {ratio.period_end} -> {PERIOD_END}, "
                f"quarter {ratio.quarter} -> None"
            )
            if not args.dry_run:
                ratio.revenue_growth_yoy = REVENUE_GROWTH
                ratio.period_end = PERIOD_END
                ratio.fiscal_year = FISCAL_YEAR
                ratio.quarter = None
            changed += 1

        statements = (
            db.query(FinancialStatementRaw)
            .filter(FinancialStatementRaw.company_id == company.id)
            .all()
        )
        for statement in statements:
            if not _looks_seeded(statement.period_end, args.force):
                continue
            target = LINE_ITEMS.get(statement.line_item)
            value_note = (
                f"value {statement.value} -> {target}" if target is not None else "value kept"
            )
            print(
                f"line    : {statement.line_item} {value_note}, "
                f"period {statement.period_start}..{statement.period_end} -> "
                f"{PERIOD_START}..{PERIOD_END}, quarter {statement.quarter} -> None"
            )
            if not args.dry_run:
                if target is not None:
                    statement.value = target
                statement.period_start = PERIOD_START
                statement.period_end = PERIOD_END
                statement.fiscal_year = FISCAL_YEAR
                statement.quarter = None
            changed += 1

        if args.dry_run:
            print(f"\ndry run: {changed} row(s) would change, nothing written")
            return 0

        db.commit()

        # The ratio and financial payloads are cached for six hours. Without
        # this, the agent keeps answering with the pre-fix numbers until the
        # entries expire, which looks exactly like the fix not working.
        cache = CacheService()
        if not cache.available:
            print("cache   : Redis unavailable, nothing to clear")
        else:
            prefix = f"{company.id}:"
            cleared = sum(
                cache.delete_prefix(namespace, prefix)
                for namespace in ("ratios", "financials")
            )
            print(f"cache   : cleared {cleared} key(s) for {prefix}")

        # Read the rows back so the operator sees what the agent will see.
        ratio = (
            db.query(FinancialRatio)
            .filter(FinancialRatio.company_id == company.id)
            .order_by(FinancialRatio.period_end.desc())
            .first()
        )
        if ratio is not None:
            print(
                f"verify  : ratios period_end={ratio.period_end} "
                f"fiscal_year={ratio.fiscal_year} quarter={ratio.quarter} "
                f"revenue_growth_yoy={ratio.revenue_growth_yoy}"
            )

        print(f"\nupdated {changed} row(s)")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    sys.exit(main())
