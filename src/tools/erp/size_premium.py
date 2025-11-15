"""
Size Premium calculation tools.
Provides functions to retrieve size premiums based on market capitalization using Kroll data.
"""

import json
from pathlib import Path
from typing import Dict, Optional
from datetime import datetime

from src.config.settings import DATA_DIR


SIZE_PREMIUM_DATA_DIR = DATA_DIR / "size_premium"


def _load_kroll_data(valuation_date: str) -> Dict:
    """
    Load Kroll size premium data.
    
    Args:
        valuation_date: Valuation date in ISO format "YYYY-MM-DD"
        
    Returns:
        Dictionary with Kroll size premium data
        
    Raises:
        FileNotFoundError: If data file not found
        ValueError: If data file is invalid
    """
    # For now, use 2022 data (can be extended to support multiple years)
    data_file = SIZE_PREMIUM_DATA_DIR / "kroll_2022.json"
    
    if not data_file.exists():
        raise FileNotFoundError(
            f"Size premium data file not found: {data_file}. "
            "Please ensure kroll_2022.json exists in data/size_premium/"
        )
    
    with open(data_file, 'r') as f:
        data = json.load(f)
    
    return data


def _find_size_premium_category(market_cap: float, kroll_data: Dict) -> Optional[Dict]:
    """
    Find the appropriate size premium category for a given market cap.
    
    Uses the mid-point capitalization to find the closest category.
    For companies larger than Category 2, returns None (0% premium).
    
    Args:
        market_cap: Market capitalization in USD
        kroll_data: Kroll data dictionary
        
    Returns:
        Category dictionary with premium information, or None if market cap is too large
    """
    categories = kroll_data.get("categories", [])
    
    if not categories:
        return None
    
    # If market cap is larger than the largest category, return None (0% premium)
    largest_category = max(categories, key=lambda x: x["mid_point_cap"])
    if market_cap > largest_category["mid_point_cap"] * 2:  # Allow some buffer
        return None
    
    # Find the category with the closest mid-point capitalization
    # Use the category where market_cap is closest to or less than the next category's mid-point
    best_match = None
    min_distance = float('inf')
    
    for category in categories:
        mid_point = category["mid_point_cap"]
        distance = abs(market_cap - mid_point)
        
        # Prefer categories where market cap is close to or slightly above mid-point
        if distance < min_distance:
            min_distance = distance
            best_match = category
    
    return best_match


def get_size_premium(
    market_cap: float,
    geography: str = "United States",
    valuation_date: str = None,
    currency: str = "USD"
) -> Dict:
    """
    Get size premium based on market capitalization using Kroll data.
    
    Note: Currently uses US Kroll data for all geographies. Currency conversion is a future enhancement.
    For best results, provide market cap in USD. The tool will apply US size premium data regardless of geography.
    
    Args:
        market_cap: Market capitalization (should be in USD for accurate results; currency conversion is a future enhancement)
        geography: Country/market (any country supported; currently uses US Kroll data for all)
        valuation_date: Valuation date in ISO format "YYYY-MM-DD" (for future multi-year support)
        currency: Currency of market_cap (USD recommended; conversion is a future enhancement)
        
    Returns:
        dict: {
            "size_premium": float (as decimal, e.g., 0.035 for 3.5%),
            "size_premium_percent": str (e.g., "3.50%"),
            "market_cap": float,
            "market_cap_formatted": str (e.g., "$45.9M"),
            "category": str (e.g., "9"),
            "category_description": str,
            "geography": str,
            "valuation_date": str,
            "source": str,
            "data_year": str,
            "audit_trail": list,
            "warnings": list
        }
        
        OR
        
        dict: {"error": str} if request fails
    """
    
    # Validate inputs
    if market_cap <= 0:
        return {"error": f"Market capitalization must be positive, got: {market_cap}"}
    
    # Note: Currently using US Kroll data for all geographies
    # Future enhancement: currency conversion and geography-specific size premium data
    if currency != "USD":
        # Warn but allow - currency conversion is a future enhancement
        warnings_list = [
            f"Currency conversion not yet implemented. Market cap provided in {currency} but size premium data is in USD. "
            f"Using market cap value as-is. For accurate results, please provide market cap in USD."
        ]
    else:
        warnings_list = []
    
    # Note: Currently using US Kroll data regardless of geography
    # Future enhancement: geography-specific size premium data sources
    if geography != "United States":
        warnings_list.append(
            f"Size premium data is from US Kroll dataset. Applying to {geography} company. "
            f"For accurate results, geography-specific size premium data may be needed (future enhancement)."
        )
    
    # Use current date if not provided
    if valuation_date is None:
        valuation_date = datetime.now().strftime("%Y-%m-%d")
    
    try:
        # Load Kroll data (currently US data, but applicable to any geography with USD market cap)
        kroll_data = _load_kroll_data(valuation_date)
        
        # Determine which year's data to use (2022 for 2022+, 2021 for earlier)
        try:
            val_date = datetime.strptime(valuation_date, "%Y-%m-%d")
            use_2022 = val_date.year >= 2022
        except ValueError:
            use_2022 = True  # Default to 2022
        
        # Find appropriate category
        category = _find_size_premium_category(market_cap, kroll_data)
        
        if category is None:
            # Market cap is too large - no size premium
            return {
                "size_premium": 0.0,
                "size_premium_percent": "0.00%",
                "market_cap": market_cap,
                "market_cap_formatted": f"${market_cap/1e6:.1f}M" if market_cap < 1e9 else f"${market_cap/1e9:.2f}B",
                "category": None,
                "category_description": "Large cap (no size premium)",
                "geography": geography,
                "valuation_date": valuation_date,
                "source": "Kroll Risk Premium Report",
                "data_year": "2022",
                "audit_trail": [
                    {
                        "step": "Size premium lookup",
                        "details": f"Market cap ${market_cap/1e6:.1f}M exceeds largest Kroll category. No size premium applied.",
                        "market_cap": market_cap
                    }
                ],
                "warnings": [
                    f"Market capitalization (${market_cap/1e6:.1f}M) exceeds the largest category in Kroll data. "
                    "Size premium set to 0%."
                ]
            }
        
        # Get premium value based on year
        if use_2022:
            premium = category["size_premium_2022"]
            premium_percent = category["size_premium_2022_percent"]
        else:
            premium = category["size_premium_2021"]
            premium_percent = category["size_premium_2021_percent"]
        
        # Format market cap for display
        if market_cap < 1e6:
            market_cap_formatted = f"${market_cap/1e3:.1f}K"
        elif market_cap < 1e9:
            market_cap_formatted = f"${market_cap/1e6:.1f}M"
        else:
            market_cap_formatted = f"${market_cap/1e9:.2f}B"
        
        # Build audit trail
        audit_trail = [
            {
                "step": "Data loading",
                "details": f"Loaded Kroll size premium data (year: {kroll_data['data_year']})",
                "source": kroll_data["source"]
            },
            {
                "step": "Category matching",
                "details": f"Matched market cap {market_cap_formatted} to Kroll category {category['category']}",
                "market_cap": market_cap,
                "category": category["category"],
                "mid_point_cap": category["mid_point_cap_formatted"]
            },
            {
                "step": "Premium selection",
                "details": f"Selected {valuation_date[:4]} premium: {premium_percent}",
                "premium": premium,
                "data_year": "2022" if use_2022 else "2021"
            }
        ]
        
        # Build warnings
        warnings = warnings_list.copy()  # Start with currency/geography warnings
        if val_date.year < 2022:
            warnings.append(
                f"Using 2021 data for {valuation_date[:4]} valuation. "
                "Consider updating to more recent data if available."
            )
        
        # Build result
        result = {
            "size_premium": premium,
            "size_premium_percent": premium_percent,
            "market_cap": market_cap,
            "market_cap_formatted": market_cap_formatted,
            "category": category["category"],
            "category_description": category["description"],
            "geography": geography,
            "valuation_date": valuation_date,
            "source": kroll_data["source"],
            "data_year": kroll_data["data_year"],
            "audit_trail": audit_trail,
            "warnings": warnings
        }
        
        return result
        
    except FileNotFoundError as e:
        return {"error": str(e)}
    except Exception as e:
        return {"error": f"Failed to calculate size premium: {str(e)}"}

