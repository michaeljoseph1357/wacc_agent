"""
Equity Risk Premium (ERP) calculation tools.
Provides functions to retrieve ERP values from Damodaran country risk premium datasets.

Formula: ERP = US_ERP + Country_CRP
"""

import pandas as pd
from datetime import datetime
from pathlib import Path
from typing import Dict, Optional, Tuple
import re

from src.config.settings import ERP_DATA_DIR
from src.tools.erp.size_premium import get_size_premium


# Excel file structure constants
# Sheet: "ERPs by country"
US_ERP_ROW = 2  # Row index (0-based) where US ERP is stored (row 3 in Excel)
US_ERP_COL = 4  # Column index (0-based) where US ERP is stored (column E in Excel)
DATE_ROW = 1  # Row index where update date is stored (row 2 in Excel)
DATE_COL = 1  # Column index where update date is stored (column B in Excel)
HEADER_ROW = 6  # Row index where column headers are stored (row 7 in Excel)
DATA_START_ROW = 7  # Row index where country data starts (row 8 in Excel)
COUNTRY_COL = 0  # Column index where country names are stored (column A in Excel)
TOTAL_ERP_COL = 4  # Column index where Total ERP (US_ERP + CRP) is stored (column E in Excel)
CRP_COL = 5  # Column index where Country Risk Premium is stored (column F in Excel)


def _get_available_vintages() -> Dict[str, str]:
    """
    Get available ERP vintage files and their dates.
    
    Returns:
        Dict mapping file paths to their update dates (as datetime)
    """
    vintages = {}
    
    # Pattern: ctryprem{Month}{Year}.xlsx
    # e.g., ctrypremJan23.xlsx, ctrypremJan24.xlsx, ctrypremJuly25.xlsx
    
    for file_path in ERP_DATA_DIR.glob("ctryprem*.xlsx"):
        # Try to extract date from filename
        filename = file_path.stem  # e.g., "ctrypremJan24"
        
        # Parse filename to get month and year
        # Format: ctryprem{Month}{YY}
        # Try to match month names (3-9 letters) followed by 2 digits
        month_names = [
            "January", "February", "March", "April", "May", "June",
            "July", "August", "September", "October", "November", "December",
            "Jan", "Feb", "Mar", "Apr", "May", "Jun",
            "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"
        ]
        
        # Sort by length (longest first) to match "January" before "Jan"
        month_names_sorted = sorted(month_names, key=len, reverse=True)
        
        matched = False
        for month_str in month_names_sorted:
            # Try to match: ctryprem{month}{2 digits}
            pattern = f"ctryprem({re.escape(month_str)})(\\d{{2}})$"
            match = re.match(pattern, filename, re.IGNORECASE)
            if match:
                matched_month = match.group(1)  # e.g., "Jan", "July"
                year_str = match.group(2)  # e.g., "23", "24"
                
                # Convert 2-digit year to 4-digit (assuming 20xx)
                year = 2000 + int(year_str)
                
                # Map month names to numbers
                month_map = {
                    "Jan": 1, "January": 1,
                    "Feb": 2, "February": 2,
                    "Mar": 3, "March": 3,
                    "Apr": 4, "April": 4,
                    "May": 5,
                    "Jun": 6, "June": 6,
                    "Jul": 7, "July": 7,
                    "Aug": 8, "August": 8,
                    "Sep": 9, "September": 9,
                    "Oct": 10, "October": 10,
                    "Nov": 11, "November": 11,
                    "Dec": 12, "December": 12,
                }
                
                # Normalize month name (capitalize first letter)
                matched_month_normalized = matched_month.capitalize()
                month = month_map.get(matched_month_normalized)
                
                if not month:
                    # Try original case
                    month = month_map.get(matched_month)
                
                if month:
                    # Use first day of month as vintage date
                    vintage_date = datetime(year, month, 1)
                    vintages[str(file_path)] = vintage_date
                    matched = True
                    break
    
    return vintages


def _select_vintage_file(valuation_date: str) -> Tuple[Optional[Path], Optional[str], Optional[str]]:
    """
    Select the appropriate vintage file based on valuation date.
    
    Uses the most recent vintage that is <= valuation_date.
    If valuation_date is before all vintages, uses the earliest vintage.
    
    Args:
        valuation_date: Valuation date in ISO format "YYYY-MM-DD"
        
    Returns:
        Tuple of (file_path, vintage_date_str, warning_message)
        If error: (None, None, error_message)
    """
    try:
        target_date = datetime.strptime(valuation_date, "%Y-%m-%d")
    except ValueError:
        return None, None, f"Invalid date format: {valuation_date}. Expected YYYY-MM-DD"
    
    vintages = _get_available_vintages()
    
    if not vintages:
        return None, None, "No ERP vintage files found in data directory"
    
    # Sort vintages by date (most recent first)
    sorted_vintages = sorted(vintages.items(), key=lambda x: x[1], reverse=True)
    
    # Find the most recent vintage <= valuation_date
    selected_file = None
    selected_date = None
    
    for file_path, vintage_date in sorted_vintages:
        if vintage_date <= target_date:
            selected_file = Path(file_path)
            selected_date = vintage_date
            break
    
    # If no vintage <= valuation_date, use the earliest available
    if selected_file is None:
        # Sort by date (earliest first)
        sorted_vintages_asc = sorted(vintages.items(), key=lambda x: x[1])
        selected_file = Path(sorted_vintages_asc[0][0])
        selected_date = sorted_vintages_asc[0][1]
        
        return (
            selected_file,
            selected_date.strftime("%Y-%m-%d"),
            f"Valuation date {valuation_date} is before earliest available vintage. Using earliest: {selected_date.strftime('%Y-%m-%d')}"
        )
    
    return (
        selected_file,
        selected_date.strftime("%Y-%m-%d"),
        None  # No warning
    )


def _normalize_country_name(country: str) -> str:
    """
    Normalize country name for matching.
    Removes common suffixes, parentheticals, and normalizes case.
    
    Args:
        country: Country name (e.g., "United Kingdom", "UK", "Spain")
        
    Returns:
        Normalized country name
    """
    if not isinstance(country, str):
        return ""
    
    # Convert to lowercase and strip whitespace
    normalized = country.strip().lower()
    
    # Remove common suffixes in parentheses (e.g., "(Principality of)", "(Republic of)")
    normalized = re.sub(r'\s*\([^)]*\)\s*', '', normalized)
    
    # Remove common prefixes/suffixes
    normalized = re.sub(r'^(the\s+|republic\s+of\s+|kingdom\s+of\s+|principality\s+of\s+)', '', normalized)
    normalized = re.sub(r'\s+(republic|kingdom|principality)$', '', normalized)
    
    # Normalize common abbreviations
    normalized = normalized.strip()
    
    return normalized


def _similarity_score(str1: str, str2: str) -> float:
    """
    Calculate a simple similarity score between two strings.
    Returns a value between 0 and 1, where 1 is an exact match.
    
    Args:
        str1: First string
        str2: Second string
        
    Returns:
        Similarity score (0-1)
    """
    if not str1 or not str2:
        return 0.0
    
    str1 = str1.lower()
    str2 = str2.lower()
    
    # Exact match
    if str1 == str2:
        return 1.0
    
    # One string contains the other
    if str1 in str2 or str2 in str1:
        return 0.8
    
    # Word-based matching
    words1 = set(str1.split())
    words2 = set(str2.split())
    
    if words1 and words2:
        intersection = words1.intersection(words2)
        union = words1.union(words2)
        if union:
            return len(intersection) / len(union)
    
    return 0.0


def _match_country(country_name: str, country_list: list) -> Optional[str]:
    """
    Match country name to entry in country list using multiple strategies.
    Handles variations in spelling, abbreviations, and common aliases.
    
    Args:
        country_name: Country name to match (user input)
        country_list: List of country names from dataset
        
    Returns:
        Matched country name from dataset, or None if not found
    """
    if not country_name or not isinstance(country_name, str):
        return None
    
    normalized_input = _normalize_country_name(country_name)
    
    # Common country name mappings (abbreviations and aliases)
    country_mappings = {
        # UK variations
        "uk": "united kingdom",
        "britain": "united kingdom",
        "great britain": "united kingdom",
        "england": "united kingdom",
        "scotland": "united kingdom",  # Note: might need adjustment
        "wales": "united kingdom",  # Note: might need adjustment
        
        # US variations
        "usa": "united states",
        "us": "united states",
        "u.s.": "united states",
        "u.s.a.": "united states",
        "america": "united states",
        "united states of america": "united states",
        
        # Other common variations
        "espan": "spain",
        "espana": "spain",
        "deutschland": "germany",
        "french": "france",
        "nederland": "netherlands",
        "holland": "netherlands",
    }
    
    # Apply mappings
    mapped_input = country_mappings.get(normalized_input, normalized_input)
    
    # Strategy 1: Exact match (case-insensitive, normalized)
    for country in country_list:
        if isinstance(country, str):
            normalized_country = _normalize_country_name(country)
            if normalized_country == mapped_input or normalized_country == normalized_input:
                return country
    
    # Strategy 2: Partial match (one contains the other)
    for country in country_list:
        if isinstance(country, str):
            normalized_country = _normalize_country_name(country)
            # Check if input is contained in country name or vice versa
            if (mapped_input in normalized_country and len(mapped_input) >= 3) or \
               (normalized_country in mapped_input and len(normalized_country) >= 3):
                return country
    
    # Strategy 3: Similarity-based matching (fuzzy match)
    best_match = None
    best_score = 0.5  # Minimum threshold
    
    for country in country_list:
        if isinstance(country, str):
            normalized_country = _normalize_country_name(country)
            score = _similarity_score(mapped_input, normalized_country)
            
            if score > best_score:
                best_score = score
                best_match = country
    
    if best_match:
        return best_match
    
    # Strategy 4: Word-based matching (check if key words match)
    input_words = set(normalized_input.split())
    if len(input_words) >= 1:
        for country in country_list:
            if isinstance(country, str):
                normalized_country = _normalize_country_name(country)
                country_words = set(normalized_country.split())
                
                # Check if at least one significant word matches
                common_words = input_words.intersection(country_words)
                # Remove very short words
                common_words = {w for w in common_words if len(w) >= 3}
                
                if common_words and len(common_words) >= 1:
                    return country
    
    return None


def _load_erp_data(file_path: Path) -> Tuple[Optional[pd.DataFrame], Optional[str], Optional[str]]:
    """
    Load ERP data from Excel file.
    
    Args:
        file_path: Path to Excel file
        
    Returns:
        Tuple of (dataframe, us_erp, update_date_str) or (None, None, error_message)
    """
    try:
        df = pd.read_excel(file_path, sheet_name="ERPs by country", header=None)
    except Exception as e:
        return None, None, f"Failed to read Excel file: {str(e)}"
    
    # Extract US ERP (mature market premium)
    try:
        us_erp_value = df.iloc[US_ERP_ROW, US_ERP_COL]
        if pd.isna(us_erp_value):
            return None, None, "US ERP value not found in expected location"
        us_erp = float(us_erp_value)
    except (IndexError, ValueError, TypeError) as e:
        return None, None, f"Failed to extract US ERP: {str(e)}"
    
    # Extract update date
    try:
        update_date = df.iloc[DATE_ROW, DATE_COL]
        if pd.isna(update_date):
            update_date_str = "Unknown"
        else:
            # Convert to string format
            if isinstance(update_date, datetime):
                update_date_str = update_date.strftime("%Y-%m-%d")
            else:
                update_date_str = str(update_date)
    except (IndexError, ValueError, TypeError):
        update_date_str = "Unknown"
    
    return df, us_erp, update_date_str


def _extract_country_crp(df: pd.DataFrame, country_name: str) -> Tuple[Optional[float], Optional[str]]:
    """
    Extract Country Risk Premium for a given country.
    
    Args:
        df: DataFrame containing ERP data
        country_name: Country name to look up
        
    Returns:
        Tuple of (crp_value, matched_country_name) or (None, error_message)
    """
    # Get country list from data
    country_series = df.iloc[DATA_START_ROW:, COUNTRY_COL]
    country_list = country_series.tolist()
    
    # Match country name
    matched_country = _match_country(country_name, country_list)
    if not matched_country:
        available_countries = [c for c in country_list if isinstance(c, str)][:20]
        return (
            None,
            f"Country '{country_name}' not found. Available countries include: {', '.join(available_countries)}..."
        )
    
    # Find row index of matched country
    country_row_idx = None
    for idx, country in enumerate(country_series):
        if country == matched_country:
            country_row_idx = DATA_START_ROW + idx
            break
    
    if country_row_idx is None:
        return None, f"Country '{matched_country}' found but row index could not be determined"
    
    # Extract CRP value
    try:
        crp_value = df.iloc[country_row_idx, CRP_COL]
        if pd.isna(crp_value):
            return None, f"Country Risk Premium not available for {matched_country}"
        crp = float(crp_value)
    except (IndexError, ValueError, TypeError) as e:
        return None, f"Failed to extract CRP for {matched_country}: {str(e)}"
    
    return crp, matched_country


def get_equity_risk_premium(
    geography: str,
    valuation_date: str,
    method: str = "damodaran",
    market_cap: Optional[float] = None,
    company_premium: Optional[float] = None,
    include_size_premium: bool = True
) -> dict:
    """
    Get equity risk premium components for cost of equity calculation.
    
    Cost of Equity Formula:
        cost_of_equity = risk_free_rate + (beta × mature_market_erp) + additional_premiums
    
    Where:
        - mature_market_erp = US_ERP (multiplied by beta)
        - additional_premiums = Country CRP + Size Premium + Company Premium (added directly)
    
    Args:
        geography: Country name (e.g., "Spain", "United Kingdom", "UK", "United States")
        valuation_date: Valuation date in ISO format "YYYY-MM-DD"
        method: Method to use (currently only "damodaran" is supported)
        market_cap: Optional market capitalization in USD (for size premium calculation)
        company_premium: Optional company-specific premium (as decimal, e.g., 0.015 for 1.5%)
        include_size_premium: If True and market_cap provided, automatically include size premium
        
    Returns:
        dict: {
            # Primary fields for cost of equity calculation
            "mature_market_erp": float (multiplied by beta),
            "mature_market_erp_percent": str,
            "additional_premiums": float (added directly, not multiplied by beta),
            "additional_premiums_percent": str,
            
            # Individual components (for transparency)
            "us_erp": float,
            "us_erp_percent": str,
            "country_crp": float,
            "country_crp_percent": str,
            "size_premium": float (0 if not applicable),
            "size_premium_percent": str,
            "company_premium": float (0 if not provided),
            "company_premium_percent": str,
            
            # Legacy fields (for backward compatibility)
            "erp": float (US_ERP + Country_CRP),
            "erp_percent": str,
            
            # Metadata
            "country": str (matched country name),
            "geography": str (input geography),
            "method": str,
            "source": str,
            "vintage_date": str,
            "valuation_date": str,
            "file_path": str,
            "cost_of_equity_formula": str,
            "formula_components": dict,
            "audit_trail": list,
            "warnings": list
        }
        
        OR
        
        dict: {"error": str} if request fails
    """
    
    if method != "damodaran":
        return {"error": f"Method '{method}' not supported. Currently only 'damodaran' is supported."}
    
    # Select appropriate vintage file
    file_path, vintage_date, vintage_warning = _select_vintage_file(valuation_date)
    if file_path is None:
        return {"error": vintage_warning or "Failed to select vintage file"}
    
    # Load ERP data
    df, us_erp, update_date_str = _load_erp_data(file_path)
    if df is None:
        return {"error": update_date_str}  # update_date_str contains error message when df is None
    
    # Extract country CRP
    crp_result = _extract_country_crp(df, geography)
    if crp_result[0] is None:
        return {"error": crp_result[1]}  # crp_result[1] contains error message
    
    country_crp, matched_country = crp_result
    
    # Initialize size premium and company premium
    size_premium = 0.0
    size_premium_data = None
    company_premium = company_premium if company_premium is not None else 0.0
    
    # Get size premium if market cap provided
    if market_cap is not None and include_size_premium:
        size_premium_result = get_size_premium(
            market_cap=market_cap,
            geography=geography,
            valuation_date=valuation_date
        )
        
        if "error" not in size_premium_result:
            size_premium = size_premium_result["size_premium"]
            size_premium_data = size_premium_result
        else:
            # If size premium lookup fails, add warning but continue
            size_premium = 0.0
    
    # Calculate additional premiums (added directly to cost of equity, not multiplied by beta)
    # These are: Country CRP + Size Premium + Company Premium
    additional_premiums = country_crp + size_premium + company_premium
    
    # Note: For cost of equity calculation:
    # cost_of_equity = risk_free_rate + (beta × mature_market_erp) + additional_premiums
    # where mature_market_erp = us_erp (multiplied by beta)
    # and additional_premiums = country_crp + size_premium + company_premium (added directly)
    
    # Build audit trail
    audit_trail = [
        {
            "step": "Vintage selection",
            "details": f"Selected vintage file: {file_path.name} (dated {vintage_date})",
            "valuation_date": valuation_date
        },
        {
            "step": "US ERP extraction",
            "details": f"Extracted US ERP (mature market premium) from dataset",
            "value": us_erp,
            "source": "Damodaran dataset"
        },
        {
            "step": "Country matching",
            "details": f"Matched input '{geography}' to dataset country '{matched_country}'",
            "input": geography,
            "matched": matched_country
        },
        {
            "step": "Country CRP extraction",
            "details": f"Extracted Country Risk Premium for {matched_country}",
            "value": country_crp,
            "source": "Damodaran dataset"
        },
        {
            "step": "Mature market ERP",
            "details": f"US ERP (mature market premium) = {us_erp:.4f} - This is multiplied by beta in cost of equity calculation",
            "value": us_erp,
            "usage": "Multiplied by beta in cost of equity"
        },
        {
            "step": "Country risk premium",
            "details": f"Country Risk Premium for {matched_country} = {country_crp:.4f} - This is added directly (not multiplied by beta)",
            "value": country_crp,
            "usage": "Added directly to cost of equity"
        }
    ]
    
    # Add size premium to audit trail if applicable
    if market_cap is not None and include_size_premium:
        if size_premium_data and "error" not in size_premium_data:
            audit_trail.append({
                "step": "Size premium lookup",
                "details": f"Looked up size premium for market cap {size_premium_data.get('market_cap_formatted', 'N/A')} = {size_premium:.4f} - This is added directly (not multiplied by beta)",
                "market_cap": market_cap,
                "category": size_premium_data.get("category"),
                "size_premium": size_premium,
                "source": size_premium_data.get("source", "Kroll Risk Premium Report"),
                "usage": "Added directly to cost of equity"
            })
        else:
            audit_trail.append({
                "step": "Size premium lookup",
                "details": "Size premium lookup failed or not applicable",
                "market_cap": market_cap,
                "size_premium": 0.0
            })
    
    # Add company premium to audit trail if provided
    if company_premium > 0:
        audit_trail.append({
            "step": "Company-specific premium",
            "details": f"Applied company-specific premium: {company_premium * 100:.2f}% ({company_premium:.4f}) - This is added directly (not multiplied by beta)",
            "company_premium": company_premium,
            "source": "User provided",
            "usage": "Added directly to cost of equity"
        })
    
    # Add additional premiums summary
    if additional_premiums > 0:
        components = []
        formula_parts = []
        if country_crp > 0:
            components.append(f"{country_crp:.4f}")
            formula_parts.append("Country CRP")
        if size_premium > 0:
            components.append(f"{size_premium:.4f}")
            formula_parts.append("Size Premium")
        if company_premium > 0:
            components.append(f"{company_premium:.4f}")
            formula_parts.append("Company Premium")
        
        audit_trail.append({
            "step": "Additional premiums calculation",
            "details": f"Calculated Additional Premiums = {' + '.join(formula_parts)} = {' + '.join(components)} = {additional_premiums:.4f}",
            "formula": "Additional Premiums = Country CRP + Size Premium + Company Premium",
            "result": additional_premiums,
            "usage": "Added directly to cost of equity (not multiplied by beta)"
        })
    
    # Build warnings list
    warnings = []
    if vintage_warning:
        warnings.append(vintage_warning)
    
    if market_cap is not None and include_size_premium and size_premium_data and "error" in size_premium_data:
        warnings.append(f"Size premium lookup failed: {size_premium_data['error']}")
    elif size_premium_data and "warnings" in size_premium_data:
        warnings.extend(size_premium_data["warnings"])
    
    # Validate company premium range
    if company_premium < 0:
        warnings.append("Company-specific premium is negative, which is unusual.")
    if company_premium > 0.10:  # 10%
        warnings.append("Company-specific premium exceeds 10%, which is very high. Please verify.")
    
    # Build result
    # Structure aligned with cost of equity formula:
    # cost_of_equity = risk_free_rate + (beta × mature_market_erp) + additional_premiums
    result = {
        # Mature market ERP (multiplied by beta in cost of equity)
        "mature_market_erp": us_erp,
        "mature_market_erp_percent": f"{us_erp * 100:.2f}%",
        
        # Individual components (for transparency)
        "us_erp": us_erp,  # Alias for backward compatibility
        "us_erp_percent": f"{us_erp * 100:.2f}%",
        "country_crp": country_crp,
        "country_crp_percent": f"{country_crp * 100:.2f}%",
        "size_premium": size_premium,
        "size_premium_percent": f"{size_premium * 100:.2f}%",
        "company_premium": company_premium,
        "company_premium_percent": f"{company_premium * 100:.2f}%",
        
        # Additional premiums (added directly, not multiplied by beta)
        "additional_premiums": additional_premiums,
        "additional_premiums_percent": f"{additional_premiums * 100:.2f}%",
        
        # Legacy fields for backward compatibility
        "erp": us_erp + country_crp,  # Base ERP (US_ERP + CRP) - kept for compatibility
        "erp_percent": f"{(us_erp + country_crp) * 100:.2f}%",
        
        # Metadata
        "country": matched_country,
        "geography": geography,
        "method": method,
        "source": "Aswath Damodaran Country Risk Premium Dataset",
        "vintage_date": vintage_date,
        "update_date": update_date_str,
        "valuation_date": valuation_date,
        "file_path": str(file_path),
        "file_name": file_path.name,
        "audit_trail": audit_trail,
        "warnings": warnings,
        
        # Cost of equity formula reference
        "cost_of_equity_formula": "cost_of_equity = risk_free_rate + (beta × mature_market_erp) + additional_premiums",
        "formula_components": {
            "mature_market_erp": {
                "value": us_erp,
                "usage": "Multiplied by beta",
                "description": "US ERP (mature market premium)"
            },
            "additional_premiums": {
                "value": additional_premiums,
                "usage": "Added directly (not multiplied by beta)",
                "components": {
                    "country_crp": country_crp,
                    "size_premium": size_premium,
                    "company_premium": company_premium
                }
            }
        }
    }
    
    # Add size premium details if available
    if size_premium_data and "error" not in size_premium_data:
        result["size_premium_data"] = {
            "market_cap": size_premium_data.get("market_cap"),
            "market_cap_formatted": size_premium_data.get("market_cap_formatted"),
            "category": size_premium_data.get("category"),
            "category_description": size_premium_data.get("category_description"),
            "source": size_premium_data.get("source"),
            "data_year": size_premium_data.get("data_year")
        }
    
    return result

