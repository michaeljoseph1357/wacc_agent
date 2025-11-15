import pytest

from src.tools.erp import size_premium


def test_get_size_premium_basic():
    result = size_premium.get_size_premium(market_cap=50_000_000, geography="United Kingdom")
    assert "error" not in result
    assert result["size_premium"] >= 0
    assert result["category"] is not None
    assert "Kroll" in result["source"]


def test_get_size_premium_large_cap_zero():
    result = size_premium.get_size_premium(market_cap=10_000_000_000)
    assert "error" not in result
    assert result["size_premium"] == 0.0
    assert "Large cap" in result["category_description"]


def test_get_size_premium_invalid_market_cap():
    result = size_premium.get_size_premium(market_cap=-100)
    assert "error" in result

