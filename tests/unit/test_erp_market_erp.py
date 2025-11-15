from pathlib import Path

import pandas as pd
import pytest

from src.tools.erp import market_erp


def test_get_equity_risk_premium_happy_path(monkeypatch):
    fake_df = pd.DataFrame()

    monkeypatch.setattr(
        market_erp,
        "_select_vintage_file",
        lambda valuation_date: (Path("ctrypremJan25.xlsx"), "2025-01-01", None),
    )
    monkeypatch.setattr(
        market_erp, "_load_erp_data", lambda file_path: (fake_df, 0.046, "2025-01-15")
    )
    monkeypatch.setattr(
        market_erp,
        "_extract_country_crp",
        lambda df, geography: (0.012, "United Kingdom"),
    )

    def fake_size_premium(**kwargs):
        return {
            "size_premium": 0.021,
            "size_premium_percent": "2.10%",
            "market_cap_formatted": "$150.0M",
            "category": "9",
            "warnings": [],
            "source": "Test Source",
        }

    monkeypatch.setattr(market_erp, "get_size_premium", fake_size_premium)

    result = market_erp.get_equity_risk_premium(
        geography="United Kingdom",
        valuation_date="2025-02-01",
        market_cap=150_000_000,
        company_premium=0.01,
    )

    assert "error" not in result
    assert result["country"] == "United Kingdom"
    assert result["mature_market_erp"] == pytest.approx(0.046)
    assert result["country_crp"] == pytest.approx(0.012)
    assert result["additional_premiums"] == pytest.approx(0.012 + 0.021 + 0.01)
    assert "audit_trail" in result and len(result["audit_trail"]) > 0


def test_get_equity_risk_premium_invalid_method():
    result = market_erp.get_equity_risk_premium("UK", "2024-12-31", method="implied")
    assert "error" in result

