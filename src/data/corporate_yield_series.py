"""
Metadata for supported corporate bond yield instruments sourced from FRED.
Used by the cost of debt workflow to present user-friendly labels, helper text,
and to map dropdown selections to FRED series identifiers.
"""

from __future__ import annotations

from textwrap import dedent

CORPORATE_YIELD_SERIES = [
    {
        "key": "treasury_5y",
        "label": "US Treasury Constant Maturity 5-Year",
        "rating_band": "Sovereign (risk-free)",
        "category": "Risk-Free",
        "instrument_type": "US Treasury Constant Maturity",
        "series_id": "DGS5",
        "source": "Federal Reserve (FRED)",
        "publisher": "Federal Reserve Bank of St. Louis",
        "publication_frequency": "Daily",
        "fred_frequency_param": "d",
        "lookback_days": 10,
        "notes": "Used as the risk-free base for 5-year lease incremental borrowing rates.",
        "include_in_debt_dropdown": False,
    },
    {
        "key": "moody_aaa",
        "label": "Moody's Seasoned Aaa Corporate Bond Yield",
        "rating_band": "AAA / Aaa (prime investment grade)",
        "category": "Investment Grade",
        "instrument_type": "Seasoned corporate bond yield",
        "series_id": "AAA",
        "source": "Moody's Investors Service via FRED",
        "publisher": "Federal Reserve Bank of St. Louis",
        "publication_frequency": "Monthly",
        "fred_frequency_param": "m",
        "lookback_days": 90,
        "notes": "Ultra high quality issuers with minimal credit risk.",
    },
    {
        "key": "moody_baa",
        "label": "Moody's Seasoned Baa Corporate Bond Yield",
        "rating_band": "BBB- / Baa2 (lower investment grade)",
        "category": "Investment Grade",
        "instrument_type": "Seasoned corporate bond yield",
        "series_id": "BAA",
        "source": "Moody's Investors Service via FRED",
        "publisher": "Federal Reserve Bank of St. Louis",
        "publication_frequency": "Monthly",
        "fred_frequency_param": "m",
        "lookback_days": 90,
        "notes": "Common WACC proxy for companies with moderate credit risk.",
        "is_default": True,
    },
    {
        "key": "ice_aaa",
        "label": "ICE BofA AAA US Corporate Effective Yield",
        "rating_band": "AAA (top tier investment grade)",
        "category": "Investment Grade",
        "instrument_type": "ICE BofA corporate bond index",
        "series_id": "BAMLC0A1CAAAEY",
        "source": "ICE Data Indices via FRED",
        "publisher": "Federal Reserve Bank of St. Louis",
        "publication_frequency": "Daily",
        "fred_frequency_param": "d",
        "lookback_days": 45,
        "notes": "Daily series capturing ultra high grade issuers.",
    },
    {
        "key": "ice_aa",
        "label": "ICE BofA AA US Corporate Effective Yield",
        "rating_band": "AA (very strong investment grade)",
        "category": "Investment Grade",
        "instrument_type": "ICE BofA corporate bond index",
        "series_id": "BAMLC0A2CAAEY",
        "source": "ICE Data Indices via FRED",
        "publisher": "Federal Reserve Bank of St. Louis",
        "publication_frequency": "Daily",
        "fred_frequency_param": "d",
        "lookback_days": 45,
        "notes": "Suitable for blue-chip balance sheets with very low leverage.",
    },
    {
        "key": "ice_a",
        "label": "ICE BofA A US Corporate Effective Yield",
        "rating_band": "A (solid investment grade)",
        "category": "Investment Grade",
        "instrument_type": "ICE BofA corporate bond index",
        "series_id": "BAMLC0A3CAEY",
        "source": "ICE Data Indices via FRED",
        "publisher": "Federal Reserve Bank of St. Louis",
        "publication_frequency": "Daily",
        "fred_frequency_param": "d",
        "lookback_days": 45,
        "notes": "Use when company has strong credit metrics but not AA/AAA.",
    },
    {
        "key": "ice_bbb",
        "label": "ICE BofA BBB US Corporate Effective Yield",
        "rating_band": "BBB (crossover / lowest investment grade)",
        "category": "Investment Grade",
        "instrument_type": "ICE BofA corporate bond index",
        "series_id": "BAMLC0A4CBBBEY",
        "source": "ICE Data Indices via FRED",
        "publisher": "Federal Reserve Bank of St. Louis",
        "publication_frequency": "Daily",
        "fred_frequency_param": "d",
        "lookback_days": 45,
        "notes": "Appropriate for levered companies on the cusp of high-yield.",
    },
    {
        "key": "ice_hy",
        "label": "ICE BofA US High Yield Index Effective Yield",
        "rating_band": "BB/B and below (high yield)",
        "category": "High Yield",
        "instrument_type": "ICE BofA corporate bond index",
        "series_id": "BAMLH0A0HYM2EY",
        "source": "ICE Data Indices via FRED",
        "publisher": "Federal Reserve Bank of St. Louis",
        "publication_frequency": "Daily",
        "fred_frequency_param": "d",
        "lookback_days": 45,
        "notes": "Use when company exhibits speculative-grade credit profiles.",
    },
]

CORPORATE_YIELD_SERIES_BY_KEY = {entry["key"]: entry for entry in CORPORATE_YIELD_SERIES}
CORPORATE_YIELD_SERIES_BY_LABEL = {entry["label"]: entry for entry in CORPORATE_YIELD_SERIES}
CORPORATE_YIELD_DROPDOWN_OPTIONS = [
    entry["label"]
    for entry in CORPORATE_YIELD_SERIES
    if entry.get("include_in_debt_dropdown", True)
]

DEFAULT_CORPORATE_YIELD_KEY = next(
    (entry["key"] for entry in CORPORATE_YIELD_SERIES if entry.get("is_default")),
    "moody_baa",
)
DEFAULT_CORPORATE_YIELD_LABEL = CORPORATE_YIELD_SERIES_BY_KEY[DEFAULT_CORPORATE_YIELD_KEY]["label"]

DEFAULT_LEASE_YIELD_KEY = "ice_bbb"
DEFAULT_LEASE_YIELD_LABEL = CORPORATE_YIELD_SERIES_BY_KEY[DEFAULT_LEASE_YIELD_KEY]["label"]
LEASE_RISK_FREE_KEY = "treasury_5y"
LEASE_RISK_FREE_LABEL = CORPORATE_YIELD_SERIES_BY_KEY[LEASE_RISK_FREE_KEY]["label"]

INSTRUMENT_AUTO_LABEL = "Auto (let agent assess credit tier)"
DEBT_INSTRUMENT_CHOICES = [INSTRUMENT_AUTO_LABEL, *CORPORATE_YIELD_DROPDOWN_OPTIONS]
LEASE_INSTRUMENT_CHOICES = [
    INSTRUMENT_AUTO_LABEL,
    DEFAULT_LEASE_YIELD_LABEL,
    *[
        entry["label"]
        for entry in CORPORATE_YIELD_SERIES
        if entry["key"] != DEFAULT_LEASE_YIELD_KEY
    ],
]


def label_to_corporate_series_key(label: str | None) -> str | None:
    """Convert a dropdown label back to its canonical key."""
    if not label:
        return None
    entry = CORPORATE_YIELD_SERIES_BY_LABEL.get(label)
    return entry["key"] if entry else None


def build_corporate_yield_helper_markdown() -> str:
    """Generate markdown table summarizing supported instruments for UI/help text."""
    header = "| Instrument | Rating Tier | Category | Source | FRED Series | Notes |"
    divider = "|---|---|---|---|---|---|"
    rows = [
        f"| `{entry['label']}` | {entry['rating_band']} | {entry['category']} | "
        f"{entry['source']} | `{entry['series_id']}` | {entry['notes']} |"
        for entry in CORPORATE_YIELD_SERIES
    ]
    summary = dedent(
        """
        **Supported corporate yield instruments (FRED):**
        - Use the dropdown to force a specific series, or leave on Auto to let the agent infer the closest match.
        - All series return yields expressed as annualized percentages.
        """
    ).strip()
    return "\n".join([summary, "", header, divider, *rows])


def build_lease_instrument_helper_markdown() -> str:
    """Helper markdown focused on 5-year lease proxies."""
    summary = dedent(
        """
        **Lease liability benchmark guidance:**
        - Default assumption: BBB-level corporate lease rate (`ICE BofA BBB US Corporate Effective Yield`).
        - 5-year US Treasury is available as a risk-free floor but should only be used with an explicit spread adjustment.
        - Adjust upward/downward by selecting the rating tier that matches the company's secured borrowing profile.
        - All series are sourced from FRED and return annualized percentages.
        """
    ).strip()
    header = "| Instrument | Purpose | Source | Notes |"
    divider = "|---|---|---|---|"
    rows = [
        f"| `{DEFAULT_LEASE_YIELD_LABEL}` | Default lease assumption (BBB credit) | ICE Data Indices via FRED | Daily corporate yield that embeds spread over risk-free |",
        f"| `{LEASE_RISK_FREE_LABEL}` | Risk-free floor (5-year Treasury) | Federal Reserve | Daily constant maturity yield; requires adding a credit spread |",
    ]
    for entry in CORPORATE_YIELD_SERIES:
        if entry["key"] in {DEFAULT_LEASE_YIELD_KEY, LEASE_RISK_FREE_KEY}:
            continue
        rows.append(
            f"| `{entry['label']}` | {entry['rating_band']} | {entry['source']} | {entry['notes']} |"
        )
    return "\n".join([summary, "", header, divider, *rows])

