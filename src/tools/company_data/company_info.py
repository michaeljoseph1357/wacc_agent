"""
Company data extraction for WACC calculations.
Extracts comprehensive company information needed for WACC components.
"""

import yfinance as yf
from datetime import datetime
from typing import Dict, Optional
from anthropic import Anthropic
import os
from dotenv import load_dotenv

load_dotenv()

from src.config.settings import ANTHROPIC_MODEL


def get_company_data(ticker: str, valuation_date: str) -> Dict:
    """
    Extract comprehensive company data for WACC calculation.
    
    Args:
        ticker: Stock ticker symbol (e.g., 'BT.L', 'VZ', 'ASML.AS')
        valuation_date: Valuation date in ISO format 'YYYY-MM-DD'
        
    Returns:
        Dictionary with company information:
        {
            "ticker": str,
            "name": str,
            "industry": str,
            "geography": str,
            "market_cap": float,
            "enterprise_value": float,
            "debt": float,
            "cash": float,
            "equity": float,
            "tax_rate": float,
            "revenue": float,
            "currency": str,
            "exchange": str,
            "sector": str,
            "sub_industry": str,
            "country": str,
            "data_date": str,
            "sources": list
        }
        
        OR
        
        {"error": str} if extraction fails
    """
    try:
        stock = yf.Ticker(ticker)
        info = stock.info
        
        # Basic company info
        name = info.get('longName') or info.get('shortName') or ticker
        sector = info.get('sector', 'Unknown')
        industry = info.get('industry', 'Unknown')
        country = info.get('country', 'Unknown')
        currency = info.get('currency', 'USD')
        exchange = info.get('exchange', 'Unknown')
        
        # Market data
        market_cap = info.get('marketCap') or info.get('enterpriseValue', 0)
        enterprise_value = info.get('enterpriseValue') or market_cap
        
        # Financial statements
        bs = stock.balance_sheet
        income = stock.income_stmt
        
        # Extract debt and cash
        total_debt = 0
        cash = 0
        
        if not bs.empty:
            # Try different possible labels for debt
            debt_labels = [
                'Total Debt',
                'Total Liabilities Net Minority Interest',
                'Long Term Debt',
                'Long Term Debt And Capital Lease Obligation'
            ]
            for label in debt_labels:
                if label in bs.index:
                    total_debt = float(bs.loc[label].iloc[0])
                    break
            
            # Try different possible labels for cash
            cash_labels = [
                'Cash And Cash Equivalents',
                'Cash Cash Equivalents And Short Term Investments',
                'Cash',
                'Cash And Short Term Investments'
            ]
            for label in cash_labels:
                if label in bs.index:
                    cash = float(bs.loc[label].iloc[0])
                    break
        
        net_debt = total_debt - cash
        equity = market_cap if market_cap else 0
        
        # Tax rate
        tax_rate = 0.20  # Default
        if not income.empty:
            tax_labels = ['Tax Provision', 'Income Tax Expense', 'Tax Expense']
            pretax_labels = ['Pretax Income', 'Income Before Tax', 'Earnings Before Tax']
            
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
                tax_rate = min(max(tax_expense / pretax_income, 0), 0.50)
        
        # Revenue
        revenue = 0
        if not income.empty:
            revenue_labels = ['Total Revenue', 'Revenue', 'Net Sales']
            for label in revenue_labels:
                if label in income.index:
                    revenue = float(income.loc[label].iloc[0])
                    break
        
        # Use LLM to classify geography and refine industry
        geography = _classify_geography_with_llm(ticker, name, country, exchange, industry)
        
        # Get most recent data date
        data_date = valuation_date
        if not bs.empty:
            try:
                data_date = bs.columns[0].strftime('%Y-%m-%d') if hasattr(bs.columns[0], 'strftime') else valuation_date
            except:
                data_date = valuation_date
        
        return {
            "ticker": ticker,
            "name": name,
            "industry": industry,
            "geography": geography,
            "market_cap": float(market_cap) if market_cap else 0,
            "enterprise_value": float(enterprise_value) if enterprise_value else 0,
            "debt": float(total_debt),
            "cash": float(cash),
            "net_debt": float(net_debt),
            "equity": float(equity),
            "tax_rate": float(tax_rate),
            "revenue": float(revenue),
            "currency": currency,
            "exchange": exchange,
            "sector": sector,
            "sub_industry": info.get('industryDisp', industry),
            "country": country,
            "data_date": data_date,
            "debt_to_equity": float(net_debt / equity) if equity > 0 else 0,
            "sources": [
                f"Yahoo Finance (yfinance) - {ticker}",
                f"Company financial statements as of {data_date}"
            ]
        }
        
    except Exception as e:
        return {"error": f"Failed to extract company data for {ticker}: {str(e)}"}


def _classify_geography_with_llm(ticker: str, name: str, country: str, exchange: str, industry: str) -> str:
    """
    Use LLM to classify geography for WACC purposes.
    Returns standardized geography name (e.g., "UK", "United States", "Europe").
    """
    # Quick mapping for common cases
    country_mapping = {
        'United States': 'United States',
        'United Kingdom': 'UK',
        'Canada': 'Canada',
        'Australia': 'Australia',
        'Japan': 'Japan',
    }
    
    if country in country_mapping:
        return country_mapping[country]
    
    # Exchange-based mapping
    if ticker.endswith('.L') or 'LSE' in exchange or 'London' in exchange:
        return 'UK'
    elif ticker.endswith('.AS') or 'Amsterdam' in exchange:
        return 'Netherlands'
    elif ticker.endswith('.PA') or 'Paris' in exchange:
        return 'France'
    elif ticker.endswith('.DE') or ticker.endswith('.XETR') or 'Frankfurt' in exchange:
        return 'Germany'
    elif ticker.endswith('.T') or 'Tokyo' in exchange:
        return 'Japan'
    elif 'NASDAQ' in exchange or 'NYSE' in exchange:
        return 'United States'
    elif 'TSX' in exchange:
        return 'Canada'
    
    # Try LLM for ambiguous cases
    try:
        api_key = os.getenv("ANTHROPIC_API_KEY")
        if not api_key:
            return country  # Fallback to raw country
        
        client = Anthropic(api_key=api_key)
        
        prompt = f"""Classify the geography for this company for WACC calculation purposes.

Company: {name}
Ticker: {ticker}
Country: {country}
Exchange: {exchange}

Return ONLY one of these standardized geography names:
- "United States" (for US companies)
- "UK" (for United Kingdom)
- "Canada", "Australia", "Japan" (for these specific countries)
- "Europe" (for other European countries)
- Or the country name if none of the above

Return only the geography name, nothing else."""

        response = client.messages.create(
            model=ANTHROPIC_MODEL,
            max_tokens=50,
            messages=[{"role": "user", "content": prompt}]
        )
        
        geography = response.content[0].text.strip()
        return geography
        
    except Exception:
        return country  # Fallback

