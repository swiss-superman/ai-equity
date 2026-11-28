"""The demo corpus must agree with itself.

Observed failure: the agent answered "20% ... for the fiscal year ending
December 31, 2025" and then listed "Revenue Growth YoY: 12%" from the ratio
table. Two problems:

* the seeded ratio rows were dated 2025-12-31 while the indexed filing was
  dated 2025-03-31, so the answer mixed two periods;
* the demo filing's own title said "Annual Report 2023".

These tests pin the single source of truth (``src/demo_corpus.py``) and check
that every generator uses it.
"""

import re
from pathlib import Path

from src import demo_corpus


REPO = Path(__file__).resolve().parents[2]
DEMO_FILING = REPO / "uploads" / "filings" / "reliance_annual_report_e2e.txt"


def test_the_demo_period_is_an_indian_fiscal_year_end():
    assert demo_corpus.DEMO_PERIOD_END.month == 3
    assert demo_corpus.DEMO_PERIOD_END.day == 31
    assert demo_corpus.DEMO_PERIOD_END.year == demo_corpus.DEMO_FISCAL_YEAR
    assert demo_corpus.DEMO_PERIOD_START < demo_corpus.DEMO_PERIOD_END


def test_the_demo_filing_states_the_same_year_as_the_metadata():
    text = DEMO_FILING.read_text(encoding="utf-8")
    match = re.search(r"Annual Report (\d{4})", text)

    assert match is not None
    assert int(match.group(1)) == demo_corpus.DEMO_FISCAL_YEAR


def test_the_demo_filing_states_an_explicit_period_end():
    text = DEMO_FILING.read_text(encoding="utf-8")

    # The agent must be able to quote a period instead of guessing one.
    assert "For the year ended 31 March" in text


def test_seed_rows_use_the_shared_period():
    from scripts import seed_db

    assert seed_db.DEMO_PERIOD_END == demo_corpus.DEMO_PERIOD_END
    assert seed_db.DEMO_PERIOD_START == demo_corpus.DEMO_PERIOD_START
    assert seed_db.DEMO_FISCAL_YEAR == demo_corpus.DEMO_FISCAL_YEAR


def test_seed_reliance_figures_match_the_indexed_filing():
    from scripts import seed_db

    ratios = seed_db.SAMPLE_RATIOS["RELIANCE"]

    assert ratios["revenue_growth_yoy"] == 0.20
    assert ratios["revenue_cr"] == 80000

    text = DEMO_FILING.read_text(encoding="utf-8")
    assert "20%" in text and "80,000 Cr" in text


def test_align_script_uses_the_shared_period():
    from scripts import align_reliance_demo

    assert align_reliance_demo.PERIOD_END == demo_corpus.DEMO_PERIOD_END
    assert align_reliance_demo.PERIOD_START == demo_corpus.DEMO_PERIOD_START
    assert align_reliance_demo.FISCAL_YEAR == demo_corpus.DEMO_FISCAL_YEAR


def test_live_g1_defaults_to_the_demo_year():
    from scripts import live_g1

    assert live_g1._resolve_year(None) == demo_corpus.DEMO_FISCAL_YEAR
    assert live_g1._resolve_year(2019) == 2019
