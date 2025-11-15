"""
Simplified GDP Deflator-based Long-term Inflation Calculator
For cross-border valuations and International Cost of Capital (ICOC) calculations.
"""
from weo import download, WEO
import pandas as pd
from datetime import datetime
from typing import Tuple, Dict, Optional
from pathlib import Path
import tempfile
import shutil

from src.config.settings import (
    WEO_DATA_DIR,
    EARLIEST_DOWNLOADABLE_YEAR,
    EARLIEST_LOCAL_YEAR,
    LATEST_REASONABLE_WEO_YEAR,
)


def determine_weo_vintage(valuation_date: str) -> Tuple[int, int]:
    """
    Determine which WEO vintage to use based on valuation date.
    
    Parameters
    ----------
    valuation_date : str
        Date in format 'YYYY-MM-DD'
    
    Returns
    -------
    tuple
        (year, release) where release is 1 (April) or 2 (October)
        
    Raises
    ------
    ValueError
        If valuation date would require WEO data before the earliest available vintage
    """
    val_date = datetime.strptime(valuation_date, '%Y-%m-%d')
    year = val_date.year
    month = val_date.month
    
    # Valuation date logic
    if month <= 4:  # Jan-Apr: use previous October
        weo_year = year - 1
    elif month <= 10:  # May-Oct: use current April
        weo_year = year
    else:  # Nov-Dec: use current October
        weo_year = year
    
    # Validate that WEO vintage is not before earliest available data
    # Note: Local files may go back to 1980, but downloads only work from 2007
    if weo_year < EARLIEST_LOCAL_YEAR:
        raise ValueError(
            f"Valuation date {valuation_date} requires WEO data from {weo_year}, "
            f"but WEO data is only available from {EARLIEST_LOCAL_YEAR} onwards. "
            f"Please use a valuation date on or after {EARLIEST_LOCAL_YEAR + 1}-01-01."
        )
    
    # Determine release
    if month <= 4:
        release = 2  # October of previous year
    elif month <= 10:
        release = 1  # April of current year
    else:
        release = 2  # October of current year
    
    return (weo_year, release)


def fetch_inflation_differential(
    base_iso: str,
    target_iso: str,
    valuation_date: str,
    weo_directory: Optional[str] = None,
    quiet: bool = True
) -> Dict:
    """
    Calculate inflation differential between two countries using WEO GDP deflator data.
    Designed for International Cost of Capital (ICOC) calculations in cross-border valuations.
    
    Parameters
    ----------
    base_iso : str
        ISO 3-letter country code for base country (e.g., 'USA' for US-based investor)
    target_iso : str
        ISO 3-letter country code for target country (e.g., 'GBR' for UK cash flows)
    valuation_date : str
        Valuation date in format 'YYYY-MM-DD'
    weo_directory : str, optional
        Directory containing downloaded WEO data. If None, checks current directory for weo_*.csv files
    quiet : bool, default True
        If False, prints progress messages (for debugging)
    
    Returns
    -------
    dict
        {
            "differential": float,  # target - base (percentage points)
            "base_inflation": float,
            "target_inflation": float,
            "data_vintage": str,
            "years_used": list[int],
            "data_quality": "high" | "medium" | "low",
            "warnings": list[str],
            "base_country": str,
            "target_country": str
        }
        
        OR
        
        {"error": str} if calculation fails
    """
    
    # Determine WEO vintage
    try:
        weo_year, weo_release = determine_weo_vintage(valuation_date)
        release_name = "April" if weo_release == 1 else "October"
    except ValueError as e:
        # This is a date validation error (too old)
        return {"error": str(e)}
    except Exception as e:
        return {"error": f"Invalid valuation date format: {e}"}
    
    # Warn if vintage is in the future (beyond typical availability)
    if weo_year > LATEST_REASONABLE_WEO_YEAR:
        warnings = []
        warnings.append(
            f"WEO vintage {release_name} {weo_year} is beyond typical availability. "
            f"Data may not exist yet and download may fail."
        )
    
    if not quiet:
        print(f"Valuation Date: {valuation_date}")
        print(f"Using WEO vintage: {release_name} {weo_year}")
    
    # Try to find WEO data locally first
    path = None
    is_xls = False
    
    # Map release to month abbreviation for .xls file naming
    month_abbrev = "apr" if weo_release == 1 else "oct"
    
    # Use WEO_DATA_DIR as default if no directory specified
    if weo_directory is None:
        weo_directory = str(WEO_DATA_DIR)
    
    # Check in specified directory
    if weo_directory:
        search_dir = Path(weo_directory)
        # Priority 1: Check for .xls files (weoapr2024all.xls, weooct2024all.xls)
        xls_pattern = f"weo{month_abbrev}{weo_year}all.xls"
        xls_candidate = search_dir / xls_pattern
        if xls_candidate.exists():
            path = xls_candidate
            is_xls = True
        else:
            # Try CSV files
            for pattern in [f"WEO_{weo_year}_{weo_release:02d}.csv", f"weo_{weo_year}_{weo_release}.csv"]:
                candidate = search_dir / pattern
                if candidate.exists():
                    path = candidate
                    break
    else:
        # Check WEO data directory first, then current directory as fallback
        weo_dir = WEO_DATA_DIR
        current_dir = Path(".")
        
        # Priority 1: Check WEO data directory for .xls files
        xls_pattern = f"weo{month_abbrev}{weo_year}all.xls"
        xls_candidate = weo_dir / xls_pattern
        if xls_candidate.exists():
            path = xls_candidate
            is_xls = True
        else:
            # Also check for files with variations like "(1)" suffix
            xls_matches = list(weo_dir.glob(f"weo{month_abbrev}{weo_year}all*.xls"))
            if xls_matches:
                path = xls_matches[0]
                is_xls = True
        
        # If not found in WEO dir, check current directory as fallback
        if path is None:
            xls_candidate = current_dir / xls_pattern
            if xls_candidate.exists():
                path = xls_candidate
                is_xls = True
            else:
                xls_matches = list(current_dir.glob(f"weo{month_abbrev}{weo_year}all*.xls"))
                if xls_matches:
                    path = xls_matches[0]
                    is_xls = True
        
        # Priority 2: Check for CSV files if no .xls found
        if path is None:
            # Try our naming convention: weo_YYYY_R.csv
            candidate = current_dir / f"weo_{weo_year}_{weo_release}.csv"
            if candidate.exists():
                path = candidate
            else:
                # Try IMF naming convention: WEO_YYYY_RR.csv
                candidate = current_dir / f"WEO_{weo_year}_{weo_release:02d}.csv"
                if candidate.exists():
                    path = candidate
                else:
                    # Fallback: search for any weo file with matching year/release
                    for csv_file in current_dir.glob("weo_*.csv"):
                        if f"{weo_year}_{weo_release}" in csv_file.stem:
                            path = csv_file
                            break
                    # Also try WEO_*.csv pattern
                    if path is None:
                        for csv_file in current_dir.glob("WEO_*.csv"):
                            if f"{weo_year}_{weo_release:02d}" in csv_file.stem:
                                path = csv_file
                                break
    
    # Download if not found locally
    if path is None:
        # Check if year is too old for download (but might be available locally)
        if weo_year < EARLIEST_DOWNLOADABLE_YEAR:
            return {
                "error": (
                    f"WEO data for {release_name} {weo_year} is not available for download "
                    f"(downloads only available from {EARLIEST_DOWNLOADABLE_YEAR} onwards). "
                    f"Please ensure you have a local .xls file named 'weo{month_abbrev}{weo_year}all.xls' "
                    f"in the project directory."
                )
            }
        
        if not quiet:
            print(f"WEO file not found locally. Downloading WEO {weo_year} Release {weo_release}...")
        try:
            downloaded_path, url = download(weo_year, weo_release)
            path = Path(downloaded_path)
            is_xls = False  # Downloaded files are typically CSV
        except Exception as e:
            error_msg = str(e)
            if "future" in error_msg.lower() or "cannot work" in error_msg.lower():
                return {
                    "error": (
                        f"Cannot download WEO data for {release_name} {weo_year}: {error_msg}. "
                        f"Please ensure you have a local .xls file named 'weo{month_abbrev}{weo_year}all.xls' "
                        f"in the project directory."
                    )
                }
            return {
                "error": (
                    f"Failed to download WEO data: {error_msg}. "
                    f"Please ensure local .xls files are available or check network connection."
                )
            }
    
    # Load the WEO data
    try:
        if is_xls:
            # Handle .xls files - WEO library may not support .xls directly
            # Try to read with pandas and convert if needed
            if not quiet:
                print(f"✓ Loading WEO data from local .xls file: {path.name}")
            
            # Try WEO library first (it might handle .xls)
            try:
                w = WEO(str(path))
                if not quiet:
                    print(f"  ✓ WEO library loaded .xls file directly")
            except Exception as e1:
                # If WEO can't handle .xls, read with pandas and convert
                if not quiet:
                    print(f"  WEO library couldn't read .xls directly, converting...")
                
                try:
                    # Read the Excel file - WEO files typically have headers in first few rows
                    # Try reading without header first to preserve structure
                    df = pd.read_excel(path, sheet_name=0, header=None)
                    
                    # Save as temporary CSV for WEO library
                    # Use the same format WEO expects (comma-separated, preserve all rows)
                    temp_csv = tempfile.NamedTemporaryFile(mode='w', suffix='.csv', delete=False, encoding='utf-8')
                    temp_csv_path = Path(temp_csv.name)
                    
                    # Write CSV preserving the structure
                    df.to_csv(temp_csv_path, index=False, header=False, encoding='utf-8')
                    temp_csv.close()
                    
                    # Load with WEO library
                    w = WEO(str(temp_csv_path))
                    
                    if not quiet:
                        print(f"  ✓ Converted and loaded successfully")
                    
                    # Clean up temp file after loading
                    try:
                        temp_csv_path.unlink()
                    except Exception:
                        pass
                except Exception as e2:
                    return {"error": f"Failed to load .xls file: {e1}. Conversion also failed: {e2}. Please ensure the file is a valid WEO Excel file."}
        else:
            # CSV file - standard WEO library handling
            w = WEO(str(path))
            if not quiet:
                print(f"✓ WEO data loaded from {path.name}")
    except Exception as e:
        return {"error": f"Failed to load WEO data from {path}: {e}. File may be corrupted or in an unsupported format."}
    
    # Get GDP deflator data (NGDP_D)
    if not quiet:
        print(f"\nRetrieving GDP deflator data (NGDP_D)...")
    
    try:
        # Filter for NGDP_D rows
        deflator_df = w.df[w.df['WEO Subject Code'] == 'NGDP_D'].copy()
        
        if deflator_df.empty:
            return {"error": "NGDP_D not found in WEO data"}
        
        # Set ISO code as index
        deflator_df = deflator_df.set_index('ISO')
        
        # Extract only year columns (they're strings like '1980', '1981', etc.)
        year_columns = [col for col in deflator_df.columns if col.isdigit()]
        deflator_data = deflator_df[year_columns].copy()
        
        # Convert to numeric and transpose so years are rows, countries are columns
        deflator_data = deflator_data.apply(pd.to_numeric, errors='coerce')
        deflator_data = deflator_data.T
        deflator_data.index = deflator_data.index.astype(int)
        deflator_data.index.name = 'year'
        
        if not quiet:
            print(f"✓ Retrieved data for {len(deflator_data.columns)} countries, years {deflator_data.index.min()}-{deflator_data.index.max()}")
        
    except Exception as e:
        return {"error": f"Failed to retrieve NGDP_D data: {e}"}
    
    # Validate countries exist
    available_countries = sorted([c for c in deflator_data.columns])
    
    if base_iso not in deflator_data.columns:
        return {
            "error": f"Country '{base_iso}' not found in NGDP_D data. Available countries (sample): {', '.join(available_countries[:20])}"
        }
    
    if target_iso not in deflator_data.columns:
        return {
            "error": f"Country '{target_iso}' not found in NGDP_D data. Available countries (sample): {', '.join(available_countries[:20])}"
        }
    
    # Extract deflator series for both countries
    base_deflator = deflator_data[base_iso].dropna()
    target_deflator = deflator_data[target_iso].dropna()
    
    if len(base_deflator) < 2:
        return {"error": f"Insufficient data for {base_iso} (need at least 2 years)"}
    if len(target_deflator) < 2:
        return {"error": f"Insufficient data for {target_iso} (need at least 2 years)"}
    
    # Get last two years for each country
    base_years = base_deflator.index[-2:]
    target_years = target_deflator.index[-2:]
    
    base_year1, base_year2 = base_years[0], base_years[1]
    target_year1, target_year2 = target_years[0], target_years[1]
    
    # Get deflator values
    base_deflator_y1 = base_deflator.iloc[-2]
    base_deflator_y2 = base_deflator.iloc[-1]
    
    target_deflator_y1 = target_deflator.iloc[-2]
    target_deflator_y2 = target_deflator.iloc[-1]
    
    # Calculate long-term inflation (% change)
    base_inflation = ((base_deflator_y2 / base_deflator_y1) - 1) * 100
    target_inflation = ((target_deflator_y2 / target_deflator_y1) - 1) * 100
    
    # Calculate differential (target - base)
    inflation_differential = target_inflation - base_inflation
    
    # Initialize warnings list if not already created
    if 'warnings' not in locals():
        warnings = []
    data_quality = "high"
    
    # Check if data is stale (>1 year old)
    val_date = datetime.strptime(valuation_date, '%Y-%m-%d')
    data_age_years = val_date.year - weo_year
    if data_age_years > 1:
        warnings.append(f"WEO data is {data_age_years} year(s) old - may not reflect current inflation trends")
        data_quality = "medium" if data_quality == "high" else "low"
    
    # Check for extreme differentials
    if abs(inflation_differential) > 5.0:
        warnings.append(f"Large inflation differential ({inflation_differential:.2f}%) - ICOC approximation may be less reliable")
        data_quality = "medium" if data_quality == "high" else "low"
    
    # Check for negative inflation (deflation)
    if base_inflation < 0 or target_inflation < 0:
        warnings.append("Negative inflation (deflation) detected - ICOC formula may need adjustment")
    
    # Return structured results for agent use
    return {
        "differential": float(inflation_differential),
        "base_inflation": float(base_inflation),
        "target_inflation": float(target_inflation),
        "data_vintage": f"{release_name} {weo_year}",
        "years_used": [int(base_year1), int(base_year2), int(target_year1), int(target_year2)],
        "data_quality": data_quality,
        "warnings": warnings,
        "base_country": base_iso,
        "target_country": target_iso,
        "valuation_date": valuation_date,
        "base_deflator_values": (float(base_deflator_y1), float(base_deflator_y2)),
        "target_deflator_values": (float(target_deflator_y1), float(target_deflator_y2))
    }


# Backward compatibility alias
def get_long_term_inflation(
    country1_code: str,
    country2_code: str,
    valuation_date: str,
    weo_directory: Optional[str] = None
) -> Dict:
    """
    Legacy function for backward compatibility.
    Note: country1_code is treated as target, country2_code as base.
    """
    result = fetch_inflation_differential(
        base_iso=country2_code,
        target_iso=country1_code,
        valuation_date=valuation_date,
        weo_directory=weo_directory,
        quiet=False
    )
    
    if "error" in result:
        raise ValueError(result["error"])
    
    # Transform to old format for compatibility
    return {
        'valuation_date': result['valuation_date'],
        'weo_vintage': result['data_vintage'],
        'weo_year': int(result['data_vintage'].split()[-1]),
        'weo_release': 1 if 'April' in result['data_vintage'] else 2,
        'country1': {
            'code': result['target_country'],
            'years': tuple(result['years_used'][2:4]),
            'deflator_values': result['target_deflator_values'],
            'long_term_inflation': result['target_inflation']
        },
        'country2': {
            'code': result['base_country'],
            'years': tuple(result['years_used'][0:2]),
            'deflator_values': result['base_deflator_values'],
            'long_term_inflation': result['base_inflation']
        },
        'inflation_differential': result['differential']
    }


# ==============================================================================
# USAGE EXAMPLE
# ==============================================================================

if __name__ == "__main__":
    
    # Example: UK company valued by US investor
    results = get_long_term_inflation(
        country1_code='GBR',
        country2_code='USA',
        valuation_date='2024-06-30'
    )
    
    print(f"\n{'='*70}")
    print("VALUATION APPLICATION")
    print(f"{'='*70}")
    print(f"\nFor cross-border valuation on {results['valuation_date']}:")
    print(f"  Base inflation assumption ({results['country2']['code']}): {results['country2']['long_term_inflation']:.2f}%")
    print(f"  Target country ({results['country1']['code']}) adjustment: {results['inflation_differential']:+.2f}%")
    print(f"  → Adjusted inflation ({results['country1']['code']}): {results['country1']['long_term_inflation']:.2f}%")