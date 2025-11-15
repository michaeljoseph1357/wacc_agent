"""
Bank of England data fetching tools.
Provides functions to retrieve UK gilt yields and other BoE data.
"""

import requests
import pandas as pd
from io import StringIO
from datetime import datetime, timedelta

from src.config.settings import (
    BOE_SERIES_CODES as SERIES_CODES,
    BOE_BASE_URL,
    BOE_LOOKBACK_DAYS,
    REQUEST_TIMEOUT,
    USER_AGENT,
)


def fetch_boe_gilt_yield(date_str: str, term: str = "10-year") -> dict:
    """
    Fetch UK gilt yield for a specific date from Bank of England.
    
    If the exact date has no data (weekend/holiday), returns the most 
    recent available data from the preceding 7 days.
    
    Args:
        date_str: Date in ISO format "YYYY-MM-DD" (e.g., "2024-03-15")
        term: "10-year" or "20-year"
    
    Returns:
        dict: {
            "rate": float,
            "rate_percent": str,
            "source": str,
            "series_code": str,
            "date": str,
            "requested_date": str,
            "term": str,
            "url": str,
            "note": str (optional - only if fallback date used)
        }
        
        OR
        
        dict: {"error": str} if request fails
    
    Examples:
        >>> result = fetch_boe_gilt_yield("2024-03-15", "10-year")
        >>> print(result["rate"])
        4.1124
        
        >>> result = fetch_boe_gilt_yield("2024-03-15", "20-year")
        >>> print(result["rate"])
        4.5234
    """
    
    # Validate term
    if term not in SERIES_CODES:
        return {"error": f"Invalid term '{term}'. Must be one of: {list(SERIES_CODES.keys())}"}
    
    series_code = SERIES_CODES[term]
    lookback_days = BOE_LOOKBACK_DAYS
    
    # Convert ISO date to datetime and calculate lookback
    try:
        target_date = datetime.strptime(date_str, "%Y-%m-%d")
    except ValueError:
        return {"error": f"Invalid date format: {date_str}. Expected YYYY-MM-DD"}
    
    start_date = target_date - timedelta(days=lookback_days)
    
    # Convert to BoE format
    boe_target = target_date.strftime("%d/%b/%Y")
    boe_start = start_date.strftime("%d/%b/%Y")
    
    # Build the request
    url = f"{BOE_BASE_URL}_iadb-fromshowcolumns.asp"
    
    params = {
        "csv.x": "yes",
        "Datefrom": boe_start,
        "Dateto": boe_target,
        "SeriesCodes": series_code,
        "CSVF": "TN",
        "UsingCodes": "Y",
        "VPD": "Y",
        "VFD": "N"
    }
    
    headers = {
        "User-Agent": USER_AGENT
    }
    
    # Make the request
    try:
        response = requests.get(url, params=params, headers=headers, timeout=REQUEST_TIMEOUT)
    except requests.exceptions.RequestException as e:
        return {"error": f"Network request failed: {str(e)}"}
    
    if response.status_code != 200:
        return {"error": f"Request failed with status {response.status_code}"}
    
    # Check if we got valid CSV data
    if not response.text or "DATE" not in response.text:
        return {"error": f"No valid data returned for {term} gilt on {date_str}"}
    
    # Parse the CSV
    try:
        df = pd.read_csv(StringIO(response.text))
    except Exception as e:
        return {"error": f"Failed to parse response: {str(e)}"}
    
    # Check if we have any data
    if len(df) == 0:
        return {
            "error": f"No {term} data available for {date_str} or the preceding {lookback_days} days"
        }
    
    # Get the most recent row
    latest_row = df.iloc[-1]
    yield_value = latest_row[series_code]
    date_value = latest_row['DATE']
    
    # Check if we used the exact date or had to look back
    used_exact_date = date_value == target_date.strftime("%d %b %Y")
    
    # Return structured data
    result = {
        "rate": float(yield_value),
        "rate_percent": f"{yield_value}%",
        "source": "Bank of England",
        "series_code": series_code,
        "date": date_value,
        "requested_date": date_str,
        "term": term,
        "url": BOE_BASE_URL
    }
    
    # Add note if we had to use a different date
    if not used_exact_date:
        result["note"] = f"Requested date {date_str} not available (weekend/holiday). Using most recent: {date_value}"
    
    return result