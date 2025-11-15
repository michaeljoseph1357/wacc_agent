import json
from types import SimpleNamespace

import pytest

from src.tools.risk_free import fred


class DummyResponse:
    def __init__(self, payload, status_code=200):
        self._payload = payload
        self.status_code = status_code

    def json(self):
        return self._payload


@pytest.fixture(autouse=True)
def fred_api_key(monkeypatch):
    monkeypatch.setenv("FRED_API_KEY", "dummy")
    yield
    monkeypatch.delenv("FRED_API_KEY", raising=False)


def test_fetch_fred_treasury_yield_success(monkeypatch):
    payload = {
        "observations": [
            {"date": "2024-03-14", "value": "."},
            {"date": "2024-03-13", "value": "4.02"},
            {"date": "2024-03-12", "value": "4.05"},
        ]
    }

    def fake_get(url, params, headers, timeout):
        return DummyResponse(payload)

    monkeypatch.setattr(fred.requests, "get", fake_get)

    result = fred.fetch_fred_treasury_yield("2024-03-15", "10-year")
    assert result["rate"] == pytest.approx(4.05)
    assert result["series_code"] == fred.SERIES_CODES["10-year"]
    assert "note" in result  # fallback date used


def test_fetch_fred_treasury_invalid_term():
    result = fred.fetch_fred_treasury_yield("2024-03-15", "30-year")
    assert "error" in result


def test_fetch_fred_corporate_yield_success(monkeypatch):
    payload = {
        "observations": [
            {"date": "2024-03-10", "value": "5.50"},
            {"date": "2024-03-15", "value": "5.74"},
        ]
    }

    def fake_get(url, params, headers, timeout):
        return DummyResponse(payload)

    monkeypatch.setattr(fred.requests, "get", fake_get)

    result = fred.fetch_fred_corporate_yield("2024-03-15", "ice_bbb")
    assert result["instrument_key"] == "ice_bbb"
    assert result["rate"] == pytest.approx(5.74)
    assert result["instrument_label"] == "ICE BofA BBB US Corporate Effective Yield"


def test_fetch_fred_corporate_missing_api_key(monkeypatch):
    monkeypatch.delenv("FRED_API_KEY", raising=False)
    result = fred.fetch_fred_corporate_yield("2024-03-15", "ice_bbb")
    assert "error" in result
    assert "FRED_API_KEY" in result["error"]

