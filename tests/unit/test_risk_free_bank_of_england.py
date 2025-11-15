import types

import pytest

from src.tools.risk_free import bank_of_england


class DummyResponse:
    def __init__(self, text: str, status_code: int = 200):
        self.text = text
        self.status_code = status_code


def test_fetch_boe_gilt_yield_success(monkeypatch):
    csv_text = "DATE,IUDMNPY\n14 Mar 2024,4.10\n15 Mar 2024,4.25\n"

    def fake_get(url, params, headers, timeout):
        return DummyResponse(csv_text)

    monkeypatch.setattr(bank_of_england.requests, "get", fake_get)

    result = bank_of_england.fetch_boe_gilt_yield("2024-03-15", "10-year")

    assert result["rate"] == pytest.approx(4.25)
    assert result["series_code"] == bank_of_england.SERIES_CODES["10-year"]
    assert result["source"] == "Bank of England"
    assert "note" not in result


def test_fetch_boe_gilt_yield_invalid_term():
    result = bank_of_england.fetch_boe_gilt_yield("2024-03-15", "30-year")
    assert "error" in result
    assert "Invalid term" in result["error"]


def test_fetch_boe_gilt_yield_lookback_note(monkeypatch):
    csv_text = "DATE,IUDMNPY\n14 Mar 2024,4.10\n"

    def fake_get(url, params, headers, timeout):
        return DummyResponse(csv_text)

    monkeypatch.setattr(bank_of_england.requests, "get", fake_get)

    result = bank_of_england.fetch_boe_gilt_yield("2024-03-15", "10-year")

    assert result["rate"] == pytest.approx(4.10)
    assert "note" in result
    assert "weekend/holiday" in result["note"]

