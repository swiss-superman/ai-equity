"""Company-name resolution must find the row that owns the filings."""

from types import SimpleNamespace

from src.agents.tools import _utils


def test_a_corporate_suffix_does_not_hide_the_company():
    assert _utils._core_name("UltraTech Cement Ltd") == "UltraTech Cement"
    assert _utils._core_name("Vodafone Idea Limited") == "Vodafone Idea"
    assert _utils._core_name("Oil and Natural Gas Corporation") == "Oil and Natural Gas"
    assert _utils._core_name("ULTRACEMCO.NS") == "ULTRACEMCO"


def test_the_row_with_filings_wins_over_a_demo_duplicate(monkeypatch):
    indexed = SimpleNamespace(
        id="indexed", name="UltraTech Cement", ticker_nse="ULTRACEMCO", ticker_bse=None
    )
    demo = SimpleNamespace(
        id="demo", name="UltraTech Cement Ltd", ticker_nse="ULTRACEMCO.NS", ticker_bse=None
    )
    monkeypatch.setattr(
        _utils,
        "_filing_count",
        lambda _db, company: 560 if company.id == "indexed" else 0,
    )

    chosen = _utils._best_candidate([demo, indexed], "UltraTech Cement Ltd", None)

    assert chosen.id == "indexed"


def test_an_exact_ticker_beats_a_name_match(monkeypatch):
    by_name = SimpleNamespace(
        id="name", name="Vodafone Idea", ticker_nse="VODAFONEIDEA", ticker_bse=None
    )
    by_ticker = SimpleNamespace(
        id="ticker", name="Vodafone Idea Ltd", ticker_nse="IDEA", ticker_bse=None
    )
    monkeypatch.setattr(_utils, "_filing_count", lambda _db, _company: 0)

    chosen = _utils._best_candidate([by_name, by_ticker], "IDEA", None)

    assert chosen.id == "ticker"
