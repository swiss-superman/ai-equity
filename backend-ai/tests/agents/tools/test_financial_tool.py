"""Regression tests for the financial tools."""

from unittest.mock import MagicMock

import src.agents.tools.financial as financial


def _fake_db():
    db = MagicMock()
    db.close = MagicMock()
    return db


def test_get_latest_financials_instantiates_service(monkeypatch):
    """The tool used to call an undefined `service` and always error out."""
    db = _fake_db()
    monkeypatch.setattr(financial, "get_db", lambda: iter([db]))
    monkeypatch.setattr(financial, "resolve_company_id", lambda company_id, _db: "uid-123")

    service = MagicMock()
    service.get_latest_financials.return_value = {"periods": [{"revenue": 100}]}
    monkeypatch.setattr(
        "src.services.financial_service.FinancialService",
        lambda _db: service,
    )

    result = financial.get_latest_financials.invoke(
        {"company_id": "TCS", "periods": 4}
    )

    assert result == {"periods": [{"revenue": 100}]}
    service.get_latest_financials.assert_called_once_with("uid-123", 4)
    db.close.assert_called_once()


def test_get_latest_financials_empty_result_is_reported(monkeypatch):
    db = _fake_db()
    monkeypatch.setattr(financial, "get_db", lambda: iter([db]))
    monkeypatch.setattr(financial, "resolve_company_id", lambda company_id, _db: "uid-123")

    service = MagicMock()
    service.get_latest_financials.return_value = {"periods": []}
    monkeypatch.setattr(
        "src.services.financial_service.FinancialService",
        lambda _db: service,
    )

    result = financial.get_latest_financials.invoke({"company_id": "TCS"})

    assert "error" in result
    assert "empty financials" in result["error"].lower()
    db.close.assert_called_once()
