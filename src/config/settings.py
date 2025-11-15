"""
Centralized configuration for damodaran-agent.

All constants, paths, and configuration values should be defined here.
"""
from pathlib import Path
from typing import Dict

# ============================================================================
# Project Paths
# ============================================================================

PROJECT_ROOT = Path(__file__).parent.parent.parent
DATA_DIR = PROJECT_ROOT / "data"
WEO_DATA_DIR = DATA_DIR / "weo"
ERP_DATA_DIR = DATA_DIR / "damo" / "crp"

# Ensure directories exist
DATA_DIR.mkdir(exist_ok=True)
WEO_DATA_DIR.mkdir(exist_ok=True)
ERP_DATA_DIR.mkdir(parents=True, exist_ok=True)

# ============================================================================
# WEO Configuration
# ============================================================================

# Earliest WEO vintage that can be downloaded via API (WEO library limitation)
EARLIEST_DOWNLOADABLE_YEAR = 2007

# Earliest WEO vintage available in local files (WEO data in files goes back to ~1980)
EARLIEST_LOCAL_YEAR = 1980

# Latest reasonable WEO year (allows for future projections, but warns if too far)
from datetime import datetime
CURRENT_YEAR = datetime.now().year
LATEST_REASONABLE_WEO_YEAR = CURRENT_YEAR + 1

# ============================================================================
# API Endpoints
# ============================================================================

BOE_BASE_URL = "https://www.bankofengland.co.uk/boeapps/database/"
FRED_BASE_URL = "https://api.stlouisfed.org/fred/"

# ============================================================================
# Series Codes
# ============================================================================

BOE_SERIES_CODES: Dict[str, str] = {
    "10-year": "IUDMNPY",  # 10-year nominal par yield (daily)
    "20-year": "IUDLNPY",  # 20-year nominal par yield (daily)
}

FRED_SERIES_CODES: Dict[str, str] = {
    "5-year": "DGS5",   # 5-Year Treasury Constant Maturity Rate
    "10-year": "DGS10",  # 10-Year Treasury Constant Maturity Rate
    "20-year": "DGS20",  # 20-Year Treasury Constant Maturity Rate
}

# ============================================================================
# Data Retrieval Settings
# ============================================================================

# Lookback days for weekend/holiday handling
BOE_LOOKBACK_DAYS = 7
FRED_LOOKBACK_DAYS = 7

# Request timeouts (seconds)
REQUEST_TIMEOUT = 10

# User agent for web requests
USER_AGENT = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"

# ============================================================================
# Agent Configuration
# ============================================================================

ANTHROPIC_MODEL = "claude-sonnet-4-20250514"
ANTHROPIC_MAX_TOKENS = 4096

