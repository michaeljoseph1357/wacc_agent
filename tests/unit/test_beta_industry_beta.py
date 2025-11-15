import pytest

from src.tools.beta import industry_beta


def test_unlever_beta_handles_negative_debt():
    levered = 1.2
    result = industry_beta.unlever_beta(levered, debt_to_equity=-0.5, tax_rate=0.25)
    assert result == pytest.approx(levered)  # negative D/E treated as zero


def test_relever_beta_applies_hamada_formula():
    unlevered = 0.9
    result = industry_beta.relever_beta(unlevered, target_debt_to_equity=0.5, tax_rate=0.21)
    expected = unlevered * (1 + (1 - 0.21) * 0.5)
    assert result == pytest.approx(expected)


def test_get_market_index_mappings():
    assert industry_beta.get_market_index("BT.L") == "^FTSE"
    assert industry_beta.get_market_index("ASML.AS") == "^AEX"
    assert industry_beta.get_market_index("XYZ") == "^GSPC"

