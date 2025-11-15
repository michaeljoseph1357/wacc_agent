"""
WACC builder service orchestrating multiple valuation components.

This module will coordinate the retrieval of:
- Risk-free rates
- ERP
- Beta
- Cost of debt
- Lease cost
- Capital structure

It will expose a high-level function run_wacc_pipeline(inputs) returning a structured
summary suitable for rendering in the UI.
"""

from dataclasses import dataclass, field
from typing import Optional, Dict, Any, Tuple, List

from datetime import datetime, timedelta

from src.tools.risk_free.fred import fetch_fred_treasury_yield, fetch_fred_corporate_yield
from src.tools.risk_free.bank_of_england import fetch_boe_gilt_yield
from src.tools.risk_free.weo_inflationdiff import fetch_inflation_differential
from src.tools.erp.market_erp import get_equity_risk_premium
from src.tools.beta.industry_beta import calculate_industry_beta, relever_beta
from src.tools.risk_free.fred import DEFAULT_CORPORATE_YIELD_KEY


@dataclass
class WACCInputs:
    valuation_date: str
    geography: str
    industry: str
    ticker: Optional[str] = None
    tax_rate: Optional[float] = None
    lease_share: Optional[float] = None
    market_cap: Optional[float] = None
    company_premium: Optional[float] = None
    target_debt_ratio: Optional[float] = None  # debt / total capital
    target_debt_to_equity: Optional[float] = None
    debt_instrument_key: Optional[str] = None
    notes: Optional[str] = None


@dataclass
class WACCComponent:
    name: str
    data: Dict[str, Any]
    warnings: list[str] = field(default_factory=list)


@dataclass
class WACCSummary:
    inputs: WACCInputs
    risk_free: Optional[WACCComponent] = None
    erp: Optional[WACCComponent] = None
    beta: Optional[WACCComponent] = None
    cost_of_debt: Optional[WACCComponent] = None
    lease_cost: Optional[WACCComponent] = None
    capital_structure: Optional[WACCComponent] = None
    cost_of_equity: Optional[Dict[str, Any]] = None
    final_wacc: Optional[Dict[str, Any]] = None
    notes: list[str] = field(default_factory=list)


US_NAMES = {"united states", "united states of america", "usa", "us", "u.s.", "america"}
UK_NAMES = {"united kingdom", "uk", "great britain", "england", "scotland"}

COUNTRY_ISO_MAP = {
    "spain": "ESP",
    "germany": "DEU",
    "france": "FRA",
    "italy": "ITA",
    "canada": "CAN",
    "mexico": "MEX",
    "brazil": "BRA",
    "india": "IND",
    "china": "CHN",
    "australia": "AUS",
    "japan": "JPN",
    "netherlands": "NLD",
    "belgium": "BEL",
    "sweden": "SWE",
    "norway": "NOR",
    "denmark": "DNK",
    "switzerland": "CHE",
    "portugal": "PRT",
    "ireland": "IRL",
    "united kingdom": "GBR",
    "uk": "GBR",
    "great britain": "GBR",
    "england": "GBR",
    "scotland": "GBR",
}


def _percent_to_decimal(value: Optional[float]) -> Optional[float]:
    if value is None:
        return None
    if value > 1:
        return value / 100.0
    return value


def _clean_rate(rate: Any) -> float:
    if rate is None:
        return 0.0
    if isinstance(rate, (int, float)):
        return float(rate)
    if isinstance(rate, str) and rate.endswith("%"):
        return float(rate.strip("%")) / 100.0
    return float(rate)


def _resolve_iso(country: str) -> Optional[str]:
    if not country:
        return None
    key = country.strip().lower()
    if key in COUNTRY_ISO_MAP:
        return COUNTRY_ISO_MAP[key]
    return None


def _fetch_treasury_with_backoff(date_str: str, tenor: str, max_lookback_days: int = 30):
    """
    Fetch FRED treasury data, backing off day-by-day if the target date is missing.

    Args:
        date_str: Requested valuation date (YYYY-MM-DD)
        tenor: Treasury tenor string understood by fetch_fred_treasury_yield
        max_lookback_days: How many calendar days to walk backward before failing

    Returns:
        Dict from fetch_fred_treasury_yield or {"error": "..."} after exhausting lookback
    """
    base_date = datetime.strptime(date_str, "%Y-%m-%d")
    for offset in range(max_lookback_days + 1):
        candidate = base_date - timedelta(days=offset)
        response = fetch_fred_treasury_yield(candidate.strftime("%Y-%m-%d"), tenor)
        if "error" not in response:
            return response
    return {
        "error": f"No {tenor} Treasury data available for {date_str} "
        f"or the preceding {max_lookback_days} days from FRED."
    }


def _build_component(name: str, data: Dict[str, Any], warnings: Optional[List[str]] = None) -> WACCComponent:
    return WACCComponent(name=name, data=data, warnings=warnings or [])


def _compute_risk_free(inputs: WACCInputs) -> WACCComponent:
    geo = (inputs.geography or "").strip()
    date = inputs.valuation_date
    warnings: List[str] = []

    if not date:
        raise ValueError("Valuation date is required.")

    lower_geo = geo.lower()

    if lower_geo in UK_NAMES:
        data = fetch_boe_gilt_yield(date, "10-year")
        if "error" in data:
            raise ValueError(f"BoE gilt fetch failed: {data['error']}")
        rate = data["rate"] / 100.0
        description = f"UK 10Y gilt ({data.get('date')})"
    elif lower_geo in US_NAMES:
        data = _fetch_treasury_with_backoff(date, "10-year")
        if "error" in data:
            raise ValueError(f"FRED 10Y fetch failed: {data['error']}")
        rate = data["rate"] / 100.0
        description = f"US 10Y Treasury ({data.get('date')})"
    else:
        # ICOC: US rate + inflation differential
        us_data = _fetch_treasury_with_backoff(date, "10-year")
        if "error" in us_data:
            raise ValueError(f"FRED 10Y fetch failed: {us_data['error']}")
        rate = us_data["rate"] / 100.0
        description = "US 10Y Treasury"

        iso = _resolve_iso(geo)
        if iso:
            diff = fetch_inflation_differential("USA", iso, date)
            if "error" not in diff:
                differential = diff["differential"] / 100.0
                rate += differential
                description = (
                    f"ICOC: US 10Y ({us_data.get('date')}) + inflation differential "
                    f"({diff['target_country']} - {diff['base_country']})"
                )
            else:
                warnings.append(diff["error"])
        else:
            warnings.append(f"No ISO mapping for '{geo}'. Using US 10Y without adjustment.")

    data = {
        "rate_percent": rate * 100,
        "description": description,
        "source": "Bank of England" if lower_geo in UK_NAMES else "Federal Reserve / ICOC",
    }
    return _build_component("risk_free", data, warnings)


def _compute_erp(inputs: WACCInputs) -> WACCComponent:
    result = get_equity_risk_premium(
        geography=inputs.geography,
        valuation_date=inputs.valuation_date,
        market_cap=inputs.market_cap,
        company_premium=inputs.company_premium or 0.0,
        include_size_premium=True,
    )
    if "error" in result:
        raise ValueError(f"ERP lookup failed: {result['error']}")

    data = {
        "mature_market_percent": result["mature_market_erp"] * 100,
        "country_risk_percent": result["country_crp"] * 100,
        "size_premium_percent": result["size_premium"] * 100,
        "company_premium_percent": (inputs.company_premium or 0.0) * 100,
        "additional_premiums_percent": result["additional_premiums"] * 100,
        "source": result.get("source"),
        "vintage_date": result.get("vintage_date"),
    }
    warnings = result.get("warnings", [])
    return _build_component("erp", data, warnings)


def _compute_beta(inputs: WACCInputs, target_debt_to_equity: Optional[float], tax_rate: float) -> Tuple[WACCComponent, float, float]:
    beta_result = calculate_industry_beta(
        industry=inputs.industry,
        geography=inputs.geography,
        valuation_date=inputs.valuation_date,
        target_debt_to_equity=None,
    )
    if "error" in beta_result:
        raise ValueError(f"Beta calculation failed: {beta_result['error']}")

    unlevered = beta_result["unlevered_beta"]
    comps = beta_result.get("comparables", [])

    # Determine target D/E from inputs or comparables
    comp_de_ratios = [
        c.get("debt_to_equity")
        for c in comps
        if isinstance(c.get("debt_to_equity"), (int, float)) and c["debt_to_equity"] >= 0
    ]
    if target_debt_to_equity is None:
        if comp_de_ratios:
            target_debt_to_equity = float(sorted(comp_de_ratios)[len(comp_de_ratios) // 2])
        else:
            target_debt_to_equity = 0.3

    avg_tax = tax_rate
    comp_taxes = [
        c.get("tax_rate")
        for c in comps
        if isinstance(c.get("tax_rate"), (int, float)) and 0 <= c["tax_rate"] <= 0.5
    ]
    if comp_taxes:
        avg_tax = float(sum(comp_taxes) / len(comp_taxes))

    relevered = relever_beta(unlevered, target_debt_to_equity, avg_tax)

    data = {
        "unlevered": unlevered,
        "relevered": relevered,
        "target_d_to_e": target_debt_to_equity,
        "comp_count": len([c for c in comps if "unlevered_beta" in c]),
        "comparables": comps,
        "summary_stats": beta_result.get("summary_stats"),
        "tax_rate_used": avg_tax,
    }
    warnings = [w["error"] for w in beta_result.get("warnings", []) if "error" in w]
    component = _build_component("beta", data, warnings)
    return component, unlevered, target_debt_to_equity


def _compute_cost_of_debt(inputs: WACCInputs, tax_rate: float) -> WACCComponent:
    instrument_key = inputs.debt_instrument_key or DEFAULT_CORPORATE_YIELD_KEY
    debt_result = fetch_fred_corporate_yield(inputs.valuation_date, instrument_key)
    if "error" in debt_result:
        raise ValueError(f"Corporate yield fetch failed: {debt_result['error']}")

    pre_tax = debt_result["rate"] / 100.0
    after_tax = pre_tax * (1 - tax_rate)

    data = {
        "pre_tax_percent": pre_tax * 100,
        "after_tax_percent": after_tax * 100,
        "instrument": debt_result.get("instrument_label"),
        "observation_date": debt_result.get("date"),
        "source": debt_result.get("source"),
    }
    return _build_component("cost_of_debt", data)


def _compute_lease_cost(inputs: WACCInputs, cost_of_debt: WACCComponent, tax_rate: float) -> WACCComponent:
    treasury_5y = fetch_fred_treasury_yield(inputs.valuation_date, "5-year")
    if "error" in treasury_5y:
        raise ValueError(f"5Y Treasury fetch failed: {treasury_5y['error']}")

    five_year_rate = treasury_5y["rate"] / 100.0
    debt_pre_tax = (cost_of_debt.data["pre_tax_percent"]) / 100.0
    risk_free_rate = five_year_rate
    spread = max(0.0, debt_pre_tax - risk_free_rate)
    lease_pre_tax = five_year_rate + spread
    lease_after_tax = lease_pre_tax * (1 - tax_rate)

    data = {
        "pre_tax_percent": lease_pre_tax * 100,
        "after_tax_percent": lease_after_tax * 100,
        "benchmark": "5-year US Treasury",
        "benchmark_date": treasury_5y.get("date"),
        "assumed_spread_percent": spread * 100,
        "lease_share_percent": (inputs.lease_share or 0.15) * 100,
    }
    return _build_component("lease_cost", data)


def _compute_capital_structure(inputs: WACCInputs, target_d_to_e: float) -> WACCComponent:
    debt_ratio = inputs.target_debt_ratio
    if debt_ratio is None:
        debt_ratio = target_d_to_e / (1 + target_d_to_e)

    lease_share = inputs.lease_share or 0.15  # portion of debt
    lease_share = max(0.0, min(lease_share, 1.0))

    debt_ratio = max(0.0, min(debt_ratio, 0.95))
    equity_ratio = 1 - debt_ratio
    lease_ratio = debt_ratio * lease_share
    corp_debt_ratio = debt_ratio - lease_ratio

    data = {
        "equity_percent": equity_ratio * 100,
        "debt_percent": corp_debt_ratio * 100,
        "lease_percent": lease_ratio * 100,
        "total_debt_percent": debt_ratio * 100,
        "lease_share_of_debt_percent": lease_share * 100,
    }
    warnings: List[str] = []
    total = equity_ratio + corp_debt_ratio + lease_ratio
    if abs(total - 1) > 0.01:
        warnings.append(f"Capital structure weights sum to {total:.2f}.")

    return _build_component("capital_structure", data, warnings)


def _compute_final_wacc(
    risk_free: WACCComponent,
    erp: WACCComponent,
    beta_comp: WACCComponent,
    cost_of_debt: WACCComponent,
    lease_cost: WACCComponent,
    capital_structure: WACCComponent,
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    rf = (risk_free.data["rate_percent"]) / 100.0
    mature = (erp.data["mature_market_percent"]) / 100.0
    additional = (erp.data["additional_premiums_percent"]) / 100.0
    beta_relevered = beta_comp.data["relevered"]

    cost_of_equity = rf + beta_relevered * mature + additional
    debt_after_tax = (cost_of_debt.data["after_tax_percent"]) / 100.0
    lease_after_tax = (lease_cost.data["after_tax_percent"]) / 100.0

    eq_weight = capital_structure.data["equity_percent"] / 100.0
    debt_weight = capital_structure.data["debt_percent"] / 100.0
    lease_weight = capital_structure.data["lease_percent"] / 100.0

    wacc = (
        eq_weight * cost_of_equity
        + debt_weight * debt_after_tax
        + lease_weight * lease_after_tax
    )

    cost_of_equity_data = {
        "percent": cost_of_equity * 100,
        "risk_free_percent": rf * 100,
        "beta": beta_relevered,
        "mature_market_erp_percent": mature * 100,
        "additional_premiums_percent": additional * 100,
    }

    final_data = {
        "percent": wacc * 100,
        "equity_contribution_percent": eq_weight * cost_of_equity * 100,
        "debt_contribution_percent": debt_weight * debt_after_tax * 100,
        "lease_contribution_percent": lease_weight * lease_after_tax * 100,
    }

    return cost_of_equity_data, final_data


def run_wacc_pipeline(inputs: WACCInputs) -> WACCSummary:
    summary = WACCSummary(inputs=inputs)

    tax_rate = inputs.tax_rate if inputs.tax_rate is not None else 0.25
    lease_share = inputs.lease_share if inputs.lease_share is not None else 0.15
    debt_instrument_key = inputs.debt_instrument_key or DEFAULT_CORPORATE_YIELD_KEY

    inputs.tax_rate = tax_rate
    inputs.lease_share = lease_share
    inputs.debt_instrument_key = debt_instrument_key

    print("[WACC] Step 1: Fetching risk-free rate...")
    risk_free = _compute_risk_free(inputs)
    summary.risk_free = risk_free

    print("[WACC] Step 2: Fetching equity risk premium...")
    erp = _compute_erp(inputs)
    summary.erp = erp

    # Determine target D/E from user inputs if provided
    target_debt_ratio = inputs.target_debt_ratio
    target_debt_to_equity = inputs.target_debt_to_equity
    if target_debt_to_equity is None and target_debt_ratio is not None and target_debt_ratio < 0.99:
        target_debt_to_equity = target_debt_ratio / (1 - target_debt_ratio)

    print("[WACC] Step 3: Calculating beta using comparables...")
    beta_component, unlevered, target_d_to_e = _compute_beta(inputs, target_debt_to_equity, tax_rate)
    summary.beta = beta_component

    print("[WACC] Step 4: Gathering cost of debt...")
    cost_of_debt = _compute_cost_of_debt(inputs, tax_rate)
    summary.cost_of_debt = cost_of_debt

    print("[WACC] Step 5: Estimating lease cost...")
    lease_cost = _compute_lease_cost(inputs, cost_of_debt, tax_rate)
    summary.lease_cost = lease_cost

    print("[WACC] Step 6: Building capital structure...")
    capital_structure = _compute_capital_structure(inputs, target_d_to_e)
    summary.capital_structure = capital_structure

    print("[WACC] Step 7: Combining components into final WACC...")
    cost_of_equity_data, final_data = _compute_final_wacc(
        risk_free,
        erp,
        beta_component,
        cost_of_debt,
        lease_cost,
        capital_structure,
    )

    summary.cost_of_equity = cost_of_equity_data
    summary.final_wacc = final_data

    print("[WACC] Pipeline complete.\n")
    return summary

