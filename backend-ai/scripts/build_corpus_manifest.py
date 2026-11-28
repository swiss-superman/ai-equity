"""Build ``research/corpus_manifest.json`` from the NSE annual reports.

The manifest is the input to ``scripts/index_corpus.py`` and is hashed into
every run manifest, so a table can be traced to the exact files that produced
it. Filenames follow the NSE pattern:

    AR_<id>_<TICKER>_<start-year>_<end-year>_...

``2024_2025`` is FY2025 (year ended 31 March 2025); ``2025_2026`` is FY2026.

Usage:
    python scripts/build_corpus_manifest.py
    python scripts/build_corpus_manifest.py --corpus-dir /path/to/pdfs
"""

import argparse
import hashlib
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CORPUS = ROOT / "reports_nse"
DEFAULT_OUTPUT = ROOT / "research" / "corpus_manifest.json"

FILENAME = re.compile(r"^AR_\d+_([A-Z]+)_(\d{4})_(\d{4})_")

COMPANIES = {
    "ONGC": {
        "name": "Oil and Natural Gas Corporation",
        "sector": "Energy",
        "industry": "Oil & Gas Exploration",
    },
    "HINDUNILVR": {
        "name": "Hindustan Unilever",
        "sector": "Consumer Staples",
        "industry": "FMCG",
    },
    "MARUTI": {
        "name": "Maruti Suzuki",
        "sector": "Automobile",
        "industry": "Passenger Vehicles",
    },
    "SUNPHARMA": {
        "name": "Sun Pharma",
        "sector": "Healthcare",
        "industry": "Pharmaceuticals",
    },
    "ULTRACEMCO": {
        "name": "UltraTech Cement",
        "sector": "Materials",
        "industry": "Cement",
    },
    "AXISBANK": {
        "name": "Axis Bank",
        "sector": "Financials",
        "industry": "Banking",
    },
    "IDEA": {
        "name": "Vodafone Idea",
        "sector": "Telecom",
        "industry": "Telecom Services",
    },
}


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def page_count(path: Path) -> int:
    import pymupdf

    with pymupdf.open(path) as document:
        return document.page_count


def build(corpus_dir: Path) -> dict:
    filings = []
    for path in sorted(corpus_dir.glob("*.pdf")):
        match = FILENAME.match(path.name)
        if not match:
            raise SystemExit(f"cannot parse ticker/year from {path.name}")
        ticker, start_year, end_year = match.groups()
        if ticker not in COMPANIES:
            raise SystemExit(f"unknown ticker {ticker} in {path.name}")
        year = int(end_year)
        filings.append({
            "file": path.name,
            "path": str(path.relative_to(ROOT)),
            "ticker": ticker,
            "company": COMPANIES[ticker]["name"],
            "sector": COMPANIES[ticker]["sector"],
            "industry": COMPANIES[ticker]["industry"],
            "fiscal_year": year,
            "fiscal_year_label": f"FY{year}",
            "period": f"{start_year}-{end_year}",
            "filing_date": f"{year}-03-31",
            "sha256": sha256(path),
            "pages": page_count(path),
            "bytes": path.stat().st_size,
            "source": "NSE corporate filings — annual reports",
            "source_url": None,
        })

    if not filings:
        raise SystemExit(f"no PDFs in {corpus_dir}")

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "corpus_dir": str(corpus_dir.relative_to(ROOT)),
        "companies": COMPANIES,
        "filings": filings,
        "totals": {
            "filings": len(filings),
            "companies": len({filing["ticker"] for filing in filings}),
            "pages": sum(filing["pages"] for filing in filings),
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus-dir", type=Path, default=DEFAULT_CORPUS)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()

    manifest = build(args.corpus_dir)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(manifest, indent=2) + "\n")

    totals = manifest["totals"]
    print(
        f"{totals['filings']} filings, {totals['companies']} companies, "
        f"{totals['pages']} pages -> {args.output}"
    )
    for filing in manifest["filings"]:
        print(
            f"  {filing['ticker']:12s} {filing['fiscal_year_label']} "
            f"{filing['pages']:4d} pages  {filing['file']}"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
