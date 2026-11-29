"""Dates and text for the demo corpus.

The demo filing is not checked in. ``DEMO_FILING_TEXT`` is the single source of
truth for its content, and the end-to-end script writes it under ``uploads/`` at
run time. It is dated FY2025 — the year ended 31 March 2025, as Indian fiscal
years do.

``seed_db.py``, ``live_g1.py`` and ``align_reliance_demo.py`` all read these
constants. They used to disagree: the seed rows were dated 2025-12-31 while the
indexed filing was dated 2025-03-31, so the agent read ``period_end`` from the
ratio row and reported "the fiscal year ending December 31, 2025" alongside an
excerpt from a filing for a different period.

A fixed year also keeps a re-run reproducible. ``live_g1.py`` used to default to
``date.today().year - 1``, so the same demo file produced different metadata
every January.
"""

from datetime import date

DEMO_FISCAL_YEAR = 2025
DEMO_PERIOD_START = date(2024, 4, 1)
DEMO_PERIOD_END = date(2025, 3, 31)

DEMO_FILING_NAME = "reliance_annual_report_e2e.txt"

DEMO_FILING_TEXT = (
    f"Reliance Industries Limited \u2014 Annual Report {DEMO_FISCAL_YEAR}\n"
    "For the year ended 31 March 2025\n"
    "Management Discussion and Analysis:\n"
    "Revenue has grown by 20% to \u20b980,000 Cr driven by retail and Jio "
    "segments. Risk Factors include market volatility, global supply chain "
    "disruptions, and regulatory changes in the telecom sector. "
    "The company reduced debt by 15% YoY maintaining a healthy balance sheet. "
    "Board approved a capex plan of \u20b915,000 Cr for renewable energy "
    "expansion."
)
