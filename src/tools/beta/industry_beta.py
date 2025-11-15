"""
Beta calculation tool for industry and company valuations.
Uses LLM to select comparables, then calculates unlevered and relevered betas.
"""

import json
import numpy as np
import pandas as pd
from datetime import datetime, timedelta
from typing import Dict, List, Optional
from sklearn.linear_model import LinearRegression

import os
import yfinance as yf
from anthropic import Anthropic
from dotenv import load_dotenv

load_dotenv()

from src.config.settings import ANTHROPIC_MODEL


def get_market_index(ticker: str) -> str:
    """
    Determine appropriate market index based on exchange.
    
    Args:
        ticker: Stock ticker symbol (e.g., 'BT.L', 'VZ', 'ASML.AS')
        
    Returns:
        Market index ticker symbol
    """
    if ticker.endswith('.L'):
        return '^FTSE'  # UK - FTSE 100
    elif ticker.endswith('.AS'):
        return '^AEX'  # Netherlands - AEX
    elif ticker.endswith('.PA'):
        return '^FCHI'  # France - CAC 40
    elif ticker.endswith('.DE') or ticker.endswith('.XETR'):
        return '^GDAXI'  # Germany - DAX
    elif ticker.endswith('.T'):
        return '^N225'  # Japan - Nikkei
    elif ticker.endswith('.TO'):
        return '^GSPTSE'  # Canada - TSX
    elif ticker.endswith('.AX'):
        return '^AXJO'  # Australia - ASX
    else:
        return '^GSPC'  # US / default to S&P 500


def get_historical_prices(ticker: str, end_date: str, lookback_years: int = 2) -> pd.Series:
    """
    Get historical closing prices using yfinance.
    
    Args:
        ticker: Stock or index ticker symbol
        end_date: End date in ISO format 'YYYY-MM-DD'
        lookback_years: Number of years of historical data
        
    Returns:
        Series of closing prices
    """
    try:
        stock = yf.Ticker(ticker)
        end_dt = datetime.fromisoformat(end_date)
        start_dt = end_dt - timedelta(days=365 * lookback_years)
        
        hist = stock.history(start=start_dt.strftime('%Y-%m-%d'), end=end_date)
        
        if hist.empty:
            raise ValueError(f"No historical data available for {ticker}")
        
        return hist['Close']
    except Exception as e:
        raise ValueError(f"Failed to fetch historical data for {ticker}: {str(e)}")


def calculate_levered_beta(stock_returns: pd.Series, market_returns: pd.Series) -> float:
    """
    Calculate levered beta using linear regression.
    
    Args:
        stock_returns: Series of stock returns
        market_returns: Series of market returns
        
    Returns:
        Levered beta (float)
    """
    # Calculate percentage returns
    stock_ret = stock_returns.pct_change().dropna()
    market_ret = market_returns.pct_change().dropna()
    
    # Align dates
    combined = pd.DataFrame({
        'stock': stock_ret,
        'market': market_ret
    }).dropna()
    
    if len(combined) < 30:  # Need minimum data points
        raise ValueError(f"Insufficient data points for regression: {len(combined)}")
    
    X = combined['market'].values.reshape(-1, 1)
    y = combined['stock'].values
    
    model = LinearRegression()
    model.fit(X, y)
    
    return float(model.coef_[0])


def get_financials(ticker: str, valuation_date: str) -> Dict:
    """
    Extract capital structure and financial metrics from yfinance.
    
    Args:
        ticker: Stock ticker symbol
        valuation_date: Valuation date in ISO format 'YYYY-MM-DD'
        
    Returns:
        Dictionary with financial metrics
    """
    try:
        stock = yf.Ticker(ticker)
        info = stock.info
        
        # Get balance sheet (most recent)
        bs = stock.balance_sheet
        income = stock.income_stmt
        
        # Market cap
        market_cap = info.get('marketCap') or info.get('enterpriseValue', 0)
        
        # Debt and cash
        total_debt = 0
        cash = 0
        
        if not bs.empty:
            # Try different possible labels
            debt_labels = ['Total Debt', 'Total Liabilities Net Minority Interest', 'Long Term Debt']
            for label in debt_labels:
                if label in bs.index:
                    total_debt = float(bs.loc[label].iloc[0])
                    break
            
            cash_labels = ['Cash And Cash Equivalents', 'Cash Cash Equivalents And Short Term Investments', 'Cash']
            for label in cash_labels:
                if label in bs.index:
                    cash = float(bs.loc[label].iloc[0])
                    break
        
        net_debt = total_debt - cash
        debt_to_equity = net_debt / market_cap if market_cap and market_cap > 0 else 0
        
        # Tax rate
        tax_rate = 0.20  # Default
        if not income.empty:
            tax_labels = ['Tax Provision', 'Income Tax Expense']
            pretax_labels = ['Pretax Income', 'Income Before Tax']
            
            tax_expense = 0
            pretax_income = 0
            
            for label in tax_labels:
                if label in income.index:
                    tax_expense = abs(float(income.loc[label].iloc[0]))
                    break
            
            for label in pretax_labels:
                if label in income.index:
                    pretax_income = abs(float(income.loc[label].iloc[0]))
                    break
            
            if pretax_income > 0:
                tax_rate = min(max(tax_expense / pretax_income, 0), 0.50)  # Clamp between 0 and 50%
        
        return {
            'market_cap': float(market_cap) if market_cap else 0,
            'total_debt': float(total_debt),
            'cash': float(cash),
            'net_debt': float(net_debt),
            'debt_to_equity': float(debt_to_equity),
            'tax_rate': float(tax_rate)
        }
    except Exception as e:
        raise ValueError(f"Failed to fetch financials for {ticker}: {str(e)}")


def unlever_beta(levered_beta: float, debt_to_equity: float, tax_rate: float) -> float:
    """
    Unlever beta using Hamada formula.
    
    Args:
        levered_beta: Levered beta
        debt_to_equity: Debt-to-equity ratio
        tax_rate: Corporate tax rate (as decimal, e.g., 0.20 for 20%)
        
    Returns:
        Unlevered beta
    """
    if debt_to_equity < 0:
        debt_to_equity = 0
    
    denominator = 1 + (1 - tax_rate) * debt_to_equity
    if denominator == 0:
        return levered_beta
    
    return levered_beta / denominator


def relever_beta(unlevered_beta: float, target_debt_to_equity: float, tax_rate: float) -> float:
    """
    Relever beta using Hamada formula.
    
    Args:
        unlevered_beta: Unlevered beta
        target_debt_to_equity: Target debt-to-equity ratio
        tax_rate: Corporate tax rate (as decimal)
        
    Returns:
        Relevered beta
    """
    if target_debt_to_equity < 0:
        target_debt_to_equity = 0
    
    return unlevered_beta * (1 + (1 - tax_rate) * target_debt_to_equity)


def calculate_industry_beta(
    industry: str,
    geography: str,
    valuation_date: str,
    target_debt_to_equity: Optional[float] = None,
    lookback_years: int = 2,
    include_tickers: Optional[List[str]] = None,
    exclude_tickers: Optional[List[str]] = None,
    custom_comparables: Optional[List[Dict]] = None
) -> Dict:
    """
    Calculate industry beta using LLM-selected comparables.
    
    This function uses an LLM to select comparable companies, then calculates
    unlevered and optionally relevered betas based on historical price data.
    
    Args:
        industry: Industry description (e.g., "telecom", "software", "retail")
        geography: Geographic market (e.g., "UK", "United States", "Europe")
        valuation_date: Valuation date in ISO format 'YYYY-MM-DD'
        target_debt_to_equity: Optional target D/E ratio for relevering
        lookback_years: Years of historical data for beta calculation (default: 2)
        include_tickers: Optional list of ticker symbols to explicitly include
        exclude_tickers: Optional list of ticker symbols to exclude
        custom_comparables: Optional list of dicts with 'name', 'ticker', 'rationale' to use instead of LLM selection
        
    Returns:
        Dictionary with beta results and comparable details
    """
    # Initialize Anthropic client
    api_key = os.getenv("ANTHROPIC_API_KEY")
    if not api_key:
        return {"error": "ANTHROPIC_API_KEY environment variable not set"}
    
    client = Anthropic(api_key=api_key)
    
    # If custom comparables provided, use them directly
    if custom_comparables:
        comps = custom_comparables
    else:
        # Step 1: LLM selects comparables
        include_context = ""
        if include_tickers:
            include_context = f"\n\nIMPORTANT: You MUST include these tickers: {', '.join(include_tickers)}"
        
        exclude_context = ""
        if exclude_tickers:
            exclude_context = f"\n\nIMPORTANT: You MUST NOT include these tickers: {', '.join(exclude_tickers)}"
        
        comp_prompt = f"""You are a valuation expert selecting comparable companies for beta calculation.

Industry: {industry}
Geography: {geography}
Valuation Date: {valuation_date}
{include_context}
{exclude_context}

Select 5-8 publicly traded companies that are good comparables. Consider:
- Primary business model alignment
- Geographic revenue exposure
- Company size and maturity
- Trading liquidity

IMPORTANT: Return valid ticker symbols including exchange suffix where needed.
Examples: 
- UK: BT.L (London), VOD.L (London), VODAFONE.L
- US: VZ (NYSE), T (NYSE), TMUS (NASDAQ)
- Europe: ASML.AS (Amsterdam), SAP.DE (Frankfurt)

Return ONLY a JSON array with this exact structure (no markdown, no code blocks):
[
    {{"name": "BT Group", "ticker": "BT.L", "rationale": "Leading UK fixed-line and mobile operator"}},
    {{"name": "Vodafone Group", "ticker": "VOD.L", "rationale": "Major UK-based mobile operator with international exposure"}}
]"""

        try:
            response = client.messages.create(
                model=ANTHROPIC_MODEL,
                max_tokens=2000,
                messages=[{"role": "user", "content": comp_prompt}]
            )
            
            # Extract JSON from response
            response_text = response.content[0].text.strip()
            
            # Remove markdown code blocks if present
            if response_text.startswith("```"):
                response_text = response_text.split("```")[1]
                if response_text.startswith("json"):
                    response_text = response_text[4:]
                response_text = response_text.strip()
            
            comps = json.loads(response_text)
            
            if not isinstance(comps, list) or len(comps) == 0:
                return {"error": "LLM did not return valid comparable companies list"}
                
        except json.JSONDecodeError as e:
            return {"error": f"Failed to parse LLM response as JSON: {str(e)}"}
        except Exception as e:
            return {"error": f"Failed to get comparables from LLM: {str(e)}"}
    
    # Apply include/exclude filters
    if include_tickers:
        # Normalize tickers for comparison (uppercase, strip)
        include_normalized = [t.upper().strip() for t in include_tickers]
        comps = [c for c in comps if c.get("ticker", "").upper().strip() in include_normalized] + \
                [c for c in comps if c.get("ticker", "").upper().strip() not in include_normalized]
    
    if exclude_tickers:
        exclude_normalized = [t.upper().strip() for t in exclude_tickers]
        comps = [c for c in comps if c.get("ticker", "").upper().strip() not in exclude_normalized]
    
    # Step 2: Extract data for each comparable
    results = []
    for comp in comps:
        try:
            ticker = comp.get("ticker", "").strip()
            name = comp.get("name", ticker)
            rationale = comp.get("rationale", "")
            
            if not ticker:
                results.append({
                    "name": name,
                    "ticker": "N/A",
                    "error": "No ticker provided"
                })
                continue
            
            # Determine market index
            market_index = get_market_index(ticker)
            
            # Get price data
            stock_data = get_historical_prices(ticker, valuation_date, lookback_years)
            market_data = get_historical_prices(market_index, valuation_date, lookback_years)
            
            # Calculate levered beta
            levered_beta = calculate_levered_beta(stock_data, market_data)
            
            # Get capital structure
            financials = get_financials(ticker, valuation_date)
            
            # Unlever
            unlevered_beta = unlever_beta(
                levered_beta,
                financials['debt_to_equity'],
                financials['tax_rate']
            )
            
            results.append({
                "name": name,
                "ticker": ticker,
                "rationale": rationale,
                "levered_beta": round(levered_beta, 3),
                "unlevered_beta": round(unlevered_beta, 3),
                "market_cap": financials['market_cap'],
                "net_debt": financials['net_debt'],
                "debt_to_equity": round(financials['debt_to_equity'], 3),
                "tax_rate": round(financials['tax_rate'], 3),
                "market_index": market_index
            })
            
        except Exception as e:
            # Log but continue with other comps
            results.append({
                "name": comp.get("name", "Unknown"),
                "ticker": comp.get("ticker", "N/A"),
                "error": str(e)
            })
    
    # Step 3: Calculate aggregate beta
    valid_results = [r for r in results if "unlevered_beta" in r]
    
    if len(valid_results) == 0:
        return {
            "error": "No valid beta calculations completed. Check ticker symbols and data availability.",
            "comparables": results
        }
    
    unlevered_betas = [r["unlevered_beta"] for r in valid_results]
    
    median_beta = float(np.median(unlevered_betas))
    mean_beta = float(np.mean(unlevered_betas))
    
    # Step 4: Re-lever if target structure provided
    relevered_beta = None
    if target_debt_to_equity is not None:
        avg_tax_rate = np.mean([r["tax_rate"] for r in valid_results])
        relevered_beta = round(relever_beta(median_beta, target_debt_to_equity, avg_tax_rate), 3)
    
    # Step 5: Format results for better presentation
    # Add formatted market cap strings for table display
    formatted_results = []
    for r in results:
        formatted_r = r.copy()
        if "market_cap" in r and r["market_cap"]:
            market_cap = r["market_cap"]
            if market_cap >= 1e12:
                formatted_r["market_cap_formatted"] = f"${market_cap/1e12:.2f}T"
            elif market_cap >= 1e9:
                formatted_r["market_cap_formatted"] = f"${market_cap/1e9:.2f}B"
            elif market_cap >= 1e6:
                formatted_r["market_cap_formatted"] = f"${market_cap/1e6:.2f}M"
            else:
                formatted_r["market_cap_formatted"] = f"${market_cap:,.0f}"
        else:
            formatted_r["market_cap_formatted"] = "N/A"
        formatted_results.append(formatted_r)
    
    # Step 6: Return comprehensive results
    return {
        "unlevered_beta": round(median_beta, 3),
        "mean_unlevered_beta": round(mean_beta, 3),
        "relevered_beta": relevered_beta,
        "target_debt_to_equity": target_debt_to_equity,
        "method": "median",
        "valuation_date": valuation_date,
        "lookback_period_years": lookback_years,
        "industry": industry,
        "geography": geography,
        "comparables": formatted_results,
        "summary_stats": {
            "count": len(valid_results),
            "min": round(float(np.min(unlevered_betas)), 3),
            "max": round(float(np.max(unlevered_betas)), 3),
            "std_dev": round(float(np.std(unlevered_betas)), 3)
        },
        "warnings": [r for r in results if "error" in r]
    }

