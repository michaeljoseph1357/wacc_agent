"""
Equity Risk Premium (ERP) tools.
Provides functions to retrieve ERP values from Damodaran datasets and size premiums.
"""

from src.tools.erp.market_erp import get_equity_risk_premium
from src.tools.erp.size_premium import get_size_premium

__all__ = ["get_equity_risk_premium", "get_size_premium"]

