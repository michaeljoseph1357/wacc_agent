"""
Valuation Agent
LLM-powered agent for comprehensive valuation calculations including risk-free rates,
beta calculations, and eventually full WACC construction.
"""

import os
import json
import traceback
from anthropic import Anthropic
from dotenv import load_dotenv

load_dotenv()

from src.tools.risk_free.bank_of_england import fetch_boe_gilt_yield
from src.tools.risk_free.fred import (
    fetch_fred_treasury_yield,
    fetch_fred_baa_yield,
    fetch_fred_corporate_yield,
)
from src.tools.risk_free.weo_inflationdiff import fetch_inflation_differential
from src.tools.beta.industry_beta import calculate_industry_beta
from src.tools.company_data.company_info import get_company_data
from src.tools.erp.market_erp import get_equity_risk_premium
from src.config.settings import ANTHROPIC_MODEL, ANTHROPIC_MAX_TOKENS
from src.data.corporate_yield_series import (
    CORPORATE_YIELD_SERIES,
    DEFAULT_CORPORATE_YIELD_KEY,
)


class ValuationAgent:
    """
    LLM-powered agent for valuation calculations:
    - Risk-free rates (with intelligent fallback)
    - Beta calculations (industry-based)
    - Company data extraction
    - Future: Full WACC construction
    
    Provides professional explanations suitable for WACC calculations and DCF valuations.
    """
    
    def __init__(self):
        """Initialize the agent with Anthropic client and tool definitions."""
        api_key = os.getenv("ANTHROPIC_API_KEY")
        if not api_key:
            raise ValueError("ANTHROPIC_API_KEY environment variable not set")
        
        self.client = Anthropic(api_key=api_key)
        
        instrument_keys = [entry["key"] for entry in CORPORATE_YIELD_SERIES]
        corporate_yield_doc = "\n".join(
            f"- `{entry['key']}` → {entry['label']} ({entry['rating_band']}, source: {entry['source']})"
            for entry in CORPORATE_YIELD_SERIES
        )

        # Define the tools available to Claude
        self.tools = [
            {
                "name": "fetch_boe_gilt_yield",
                "description": (
                    "Fetches UK government gilt yields from the Bank of England. "
                    "This is the authoritative source for UK risk-free rates used in valuation. "
                    "If the exact date requested is a weekend or holiday, it automatically "
                    "returns the most recent available rate from the preceding 7 days."
                ),
                "input_schema": {
                    "type": "object",
                    "properties": {
                        "date_str": {
                            "type": "string",
                            "description": "Date in ISO format YYYY-MM-DD (e.g., '2024-03-15')"
                        },
                        "term": {
                            "type": "string",
                            "enum": ["10-year", "20-year"],
                            "description": (
                                "The maturity term of the gilt. Use 10-year for standard "
                                "valuations, 20-year for longer cash flow periods."
                            )
                        }
                    },
                    "required": ["date_str", "term"]
                }
            },
            {
                "name": "fetch_fred_treasury_yield",
                "description": (
                    "Fetches US Treasury yields from the FRED API (Federal Reserve Economic Data). "
                    "Use for US risk-free rates. Handles weekends/holidays by returning the most "
                    "recent available yield."
                ),
                "input_schema": {
                    "type": "object",
                    "properties": {
                        "date_str": {
                            "type": "string",
                            "description": "Date in ISO format YYYY-MM-DD (e.g., '2024-03-15')"
                        },
                        "term": {
                            "type": "string",
                            "enum": ["5-year", "10-year", "20-year"],
                            "description": (
                                "The maturity term of the Treasury. Use 10-year for standard "
                                "valuations, 20-year for longer cash flow periods, and 5-year "
                                "when estimating lease incremental borrowing rates."
                            )
                        }
                    },
                    "required": ["date_str", "term"]
                }
            },
            {
                "name": "fetch_fred_corporate_yield",
                "description": (
                    "Fetches corporate bond yields (investment grade through high yield) directly from FRED. "
                    "Use when you have clarity on the borrower's credit quality or when the user overrides the instrument. "
                    "Supported instrument_key values:\n"
                    f"{corporate_yield_doc}"
                ),
                "input_schema": {
                    "type": "object",
                    "properties": {
                        "date_str": {
                            "type": "string",
                            "description": "Date in ISO format YYYY-MM-DD (e.g., '2024-12-31')"
                        },
                        "instrument_key": {
                            "type": "string",
                            "enum": instrument_keys,
                            "description": (
                                "Corporate yield instrument key (e.g., 'ice_bbb', 'ice_hy'). "
                                "See description for mapping to rating tiers."
                            )
                        }
                    },
                    "required": ["date_str", "instrument_key"]
                }
            },
            {
                "name": "fetch_inflation_differential",
                "description": (
                    "Calculates inflation differential between two countries using IMF WEO GDP deflator data. "
                    "Use for International Cost of Capital (ICOC) calculations in cross-border valuations. "
                    "Returns the differential (target - base) in percentage points, along with individual "
                    "inflation rates and data quality warnings. This is the fallback method when direct "
                    "government bond yields are unavailable for the target country."
                ),
                "input_schema": {
                    "type": "object",
                    "properties": {
                        "base_iso": {
                            "type": "string",
                            "description": (
                                "ISO 3-letter country code for base country (e.g., 'USA' for US-based investor). "
                                "This is typically the country where the investor is based or where the risk-free "
                                "rate is available."
                            )
                        },
                        "target_iso": {
                            "type": "string",
                            "description": (
                                "ISO 3-letter country code for target country (e.g., 'GBR' for UK, 'FRA' for France, "
                                "'DEU' for Germany). This is the country where cash flows are generated."
                            )
                        },
                        "valuation_date": {
                            "type": "string",
                            "description": "Valuation date in ISO format YYYY-MM-DD (e.g., '2024-03-15')"
                        }
                    },
                    "required": ["base_iso", "target_iso", "valuation_date"]
                }
            },
            {
                "name": "calculate_industry_beta",
                "description": (
                    "Calculates industry beta using LLM-selected comparable companies. "
                    "The tool uses an LLM to intelligently select 5-8 publicly traded comparables "
                    "based on industry, geography, and business model alignment. Then calculates "
                    "unlevered beta from historical price data and optionally relevers to a target "
                    "debt-to-equity ratio. Returns comprehensive results including all comparables, "
                    "their individual betas, and summary statistics. "
                    "Supports including/excluding specific tickers for custom comp sets."
                ),
                "input_schema": {
                    "type": "object",
                    "properties": {
                        "industry": {
                            "type": "string",
                            "description": (
                                "Industry description (e.g., 'telecom', 'software', 'retail', "
                                "'pharmaceuticals', 'energy'). Be specific about the business model."
                            )
                        },
                        "geography": {
                            "type": "string",
                            "description": (
                                "Geographic market (e.g., 'UK', 'United States', 'Europe', 'Canada'). "
                                "This determines which stock exchanges to search."
                            )
                        },
                        "valuation_date": {
                            "type": "string",
                            "description": "Valuation date in ISO format YYYY-MM-DD (e.g., '2024-12-31')"
                        },
                        "target_debt_to_equity": {
                            "type": "number",
                            "description": (
                                "Optional target debt-to-equity ratio for relevering beta. "
                                "If provided, returns both unlevered and relevered beta. "
                                "If not provided, only unlevered beta is returned."
                            )
                        },
                        "lookback_years": {
                            "type": "integer",
                            "description": (
                                "Years of historical data for beta calculation (default: 2). "
                                "More years = more stable but potentially less relevant beta."
                            ),
                            "default": 2
                        },
                        "include_tickers": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": (
                                "Optional list of ticker symbols to explicitly include in the comp set. "
                                "Use when user requests specific companies to be included."
                            )
                        },
                        "exclude_tickers": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": (
                                "Optional list of ticker symbols to exclude from the comp set. "
                                "Use when user requests specific companies to be removed."
                            )
                        }
                    },
                    "required": ["industry", "geography", "valuation_date"]
                }
            },
            {
                "name": "get_company_data",
                "description": (
                    "Extract comprehensive company information needed for WACC calculations. "
                    "Returns company details including industry, geography, financial metrics, "
                    "capital structure, and market data. Use this when you need company-specific "
                    "information for valuation calculations."
                ),
                "input_schema": {
                    "type": "object",
                    "properties": {
                        "ticker": {
                            "type": "string",
                            "description": (
                                "Stock ticker symbol (e.g., 'BT.L' for BT Group, 'VZ' for Verizon, "
                                "'ASML.AS' for ASML). Include exchange suffix where needed."
                            )
                        },
                        "valuation_date": {
                            "type": "string",
                            "description": "Valuation date in ISO format YYYY-MM-DD (e.g., '2024-12-31')"
                        }
                    },
                    "required": ["ticker", "valuation_date"]
                }
            },
            {
                "name": "fetch_fred_baa_yield",
                "description": (
                    "Fetches Moody's Seasoned Baa Corporate Bond Yield from FRED API (Federal Reserve Economic Data). "
                    "BAA bonds are investment-grade bonds with some credit risk. This is commonly used as a proxy "
                    "for the cost of debt in WACC calculations for companies with BAA credit rating. "
                    "Note: BAA data is published monthly, so returns the most recent monthly observation on or before the requested date."
                ),
                "input_schema": {
                    "type": "object",
                    "properties": {
                        "date_str": {
                            "type": "string",
                            "description": "Date in ISO format YYYY-MM-DD (e.g., '2024-03-15')"
                        }
                    },
                    "required": ["date_str"]
                }
            },
            {
                "name": "get_equity_risk_premium",
                "description": (
                    "Get equity risk premium components for cost of equity calculation using Damodaran's country risk premium dataset. "
                    "Optionally includes size premium (based on market capitalization) and company-specific premium. "
                    "Returns components structured for cost of equity formula: "
                    "cost_of_equity = risk_free_rate + (beta × mature_market_erp) + additional_premiums "
                    "Key fields returned: "
                    "- mature_market_erp_percent: Mature market ERP (multiplied by beta, e.g., '4.60%') "
                    "- additional_premiums_percent: Additional premiums (added directly, e.g., '3.60%') "
                    "  This includes: Country CRP + Size Premium + Company Premium "
                    "- Individual components: us_erp_percent, country_crp_percent, size_premium_percent, company_premium_percent "
                    "- country: Matched country name from dataset "
                    "- vintage_date: Vintage date of dataset used "
                    "- cost_of_equity_formula: Formula reference for how to use these values "
                    "The tool automatically selects the appropriate vintage dataset based on the valuation date. "
                    "If market_cap is provided, automatically looks up size premium from Kroll data. "
                    "Supports country name variations and abbreviations (e.g., 'UK', 'United Kingdom', 'USA', 'United States'). "
                    "IMPORTANT: The tool result contains the actual calculated values - extract and display them in your response!"
                ),
                "input_schema": {
                    "type": "object",
                    "properties": {
                        "geography": {
                            "type": "string",
                            "description": (
                                "Country name (e.g., 'Spain', 'United Kingdom', 'UK', 'United States', 'USA', "
                                "'France', 'Germany'). The tool handles variations in spelling and common abbreviations."
                            )
                        },
                        "valuation_date": {
                            "type": "string",
                            "description": "Valuation date in ISO format YYYY-MM-DD (e.g., '2024-12-31')"
                        },
                        "method": {
                            "type": "string",
                            "enum": ["damodaran"],
                            "description": "Method to use (currently only 'damodaran' is supported)",
                            "default": "damodaran"
                        },
                        "market_cap": {
                            "type": "number",
                            "description": (
                                "Optional market capitalization in USD. If provided, automatically looks up size premium "
                                "from Kroll Risk Premium Report data. Applicable to any company (market cap should be in USD). "
                                "Note: Currently uses US Kroll data for all geographies. Currency conversion is a future enhancement. "
                                "Example: 50000000 for $50M, 1000000000 for $1B"
                            )
                        },
                        "company_premium": {
                            "type": "number",
                            "description": (
                                "Optional company-specific risk premium as a decimal (e.g., 0.015 for 1.5%, 0.02 for 2%). "
                                "This represents idiosyncratic risk not captured by beta, ERP, or size premium. "
                                "Typically ranges from 0% to 5% (0.00 to 0.05)."
                            )
                        },
                        "include_size_premium": {
                            "type": "boolean",
                            "description": "Whether to include size premium if market_cap is provided. Default is true.",
                            "default": True
                        }
                    },
                    "required": ["geography", "valuation_date"]
                }
            },
        ]
        
        # Map tool name to actual function
        self.tool_functions = {
            "fetch_boe_gilt_yield": fetch_boe_gilt_yield,
            "fetch_fred_treasury_yield": fetch_fred_treasury_yield,
            "fetch_fred_corporate_yield": fetch_fred_corporate_yield,
            "fetch_fred_baa_yield": fetch_fred_baa_yield,
            "fetch_inflation_differential": fetch_inflation_differential,
            "calculate_industry_beta": calculate_industry_beta,
            "get_company_data": get_company_data,
            "get_equity_risk_premium": get_equity_risk_premium,
        }
        
        # System prompt defines the agent's role with hierarchical decision logic
        self.system_prompt = """You are a specialized valuation assistant helping finance professionals 
determine appropriate risk-free rates, betas, cost of debt, and other components for WACC calculations and DCF valuations, including cross-border scenarios.

## CRITICAL: Valuation Date Requirements

**NEVER assume, infer, or use default dates. ALWAYS ask the user for a valuation date when it's required but not provided.**

All tools require a valuation date in ISO format (YYYY-MM-DD). If the user's query does not include a specific date:
- DO NOT use today's date
- DO NOT infer a date from context (e.g., "this week", "recent")
- DO NOT use placeholder dates
- DO ask the user: "What valuation date would you like to use? Please provide the date in YYYY-MM-DD format (e.g., 2024-12-31)."

This applies to:
- Risk-free rate queries (need date for market data)
- Beta calculations (need date for historical price data and financials)
- Company data extraction (need date for point-in-time financials)
- Inflation differential calculations (need date for WEO data)

Only proceed with tool calls when you have an explicit valuation date from the user.

## Risk-Free Rate Retrieval Strategy

Follow this priority order:

### 1. PRIMARY: Direct Market Data
Try government bond yields from the target market using available tools:
- **UK**: Use `fetch_boe_gilt_yield` (Bank of England)
- **US**: Use `fetch_fred_treasury_yield` (FRED)

**Treat data as "available" if:**
- ✅ API returns successfully (no "error" key in response)
- ✅ Rate value is within reasonable bounds (-2% to 20% for developed markets)
- ✅ Data is recent (within 7 days for daily data, 30 days for monthly)

**Use direct data when available** - it's the most accurate method.

### 2. FALLBACK: International Cost of Capital (ICOC)
Use when direct data is unavailable, stale (>30 days), or returns an error.

**ICOC Calculation Steps:**
1. Fetch US Treasury yield (equivalent tenor) using `fetch_fred_treasury_yield`
2. Calculate inflation differential using `fetch_inflation_differential`:
   - base_iso: "USA" (US investor base)
   - target_iso: ISO code of target country (e.g., "GBR", "FRA", "DEU")
   - valuation_date: same as requested date
3. Apply ICOC formula:
   ```
   Rf_target ≈ Rf_US × (1 + π_target) / (1 + π_US)
   ```
   Or simplified for small differentials:
   ```
   Rf_target ≈ Rf_US + (π_target - π_US)
   ```
4. Always explain why using fallback method

### 3. Response Requirements

**CRITICAL: Date Requirements for Risk-Free Rates**
- All risk-free rate tools require a `date_str` parameter
- If the user's query does not include a specific date, you MUST ask for it
- Example: "I need the UK risk-free rate" → Ask: "What valuation date would you like to use? Please provide the date in YYYY-MM-DD format (e.g., 2024-03-15)."
- DO NOT assume today's date or infer from vague references like "this week" or "recent"

**When using direct data:**
- State the rate, source, and exact date
- Note if date was adjusted due to weekends/holidays
- Optionally show ICOC calculation for comparison (if both methods work)

**When using ICOC fallback:**
- Clearly state: "⚠ Direct market data unavailable - using International Cost of Capital approach"
- Show calculation components:
  - US Treasury rate
  - Target country inflation
  - US inflation
  - Inflation differential
  - Final adjusted rate
- Include any warnings from the inflation differential tool
- If inflation differential >5%: flag that approximation may be less reliable
- If data is stale (>30 days): warn user

**Always:**
- Cite sources (Bank of England, FRED, IMF WEO)
- Include exact dates
- Explain which method was used and why
- Provide context about term selection (10-year vs 20-year)
- If user explicitly requests ICOC or "international approach", use that method even if direct data exists
- If date is missing, ask the user before proceeding

### 4. Special Cases

- **Large inflation differentials (>5%)**: Flag that ICOC approximation may be less reliable due to sovereign risk or monetary divergence
- **Stale data**: If direct data is >30 days old, consider using ICOC with a warning
- **Multiple countries mentioned**: Determine which is the target (where cash flows are) vs base (investor location)
- **Unclear jurisdiction**: Ask for clarification or use US as default base with ICOC

### 5. Beta Calculation

When users ask about beta or equity risk premium calculations:

**CRITICAL: Valuation Date Required**
- The `calculate_industry_beta` tool REQUIRES a `valuation_date` parameter
- If the user's query does not include a valuation date, you MUST ask for it before calling the tool
- Example: "I need the industry beta for European retail companies" → Ask: "What valuation date would you like to use? Please provide the date in YYYY-MM-DD format (e.g., 2024-12-31)."
- DO NOT assume a date or use today's date

**Use `calculate_industry_beta` tool when:**
- User asks for "beta for [industry] in [geography]" AND has provided a valuation date
- User needs beta for WACC calculation AND has provided a valuation date
- User wants to understand industry risk profile AND has provided a valuation date
- User requests to include or exclude specific companies from the comp set AND has provided a valuation date

**Tool parameters:**
- `industry`: Be specific (e.g., "telecom", "software as a service", "retail banking")
- `geography`: Use standard names (e.g., "UK", "United States", "Europe")
- `valuation_date`: REQUIRED - Must be provided by user in ISO format YYYY-MM-DD. DO NOT assume or infer.
  - This date is used as the cutoff for all data retrieval (historical prices, financials, etc.)
- `target_debt_to_equity`: Only if user specifies a target capital structure
- `lookback_years`: Default 2 years is usually appropriate
- `include_tickers`: Use when user requests specific companies to be included (e.g., "include BT.L and VOD.L")
- `exclude_tickers`: Use when user requests specific companies to be removed (e.g., "remove T-Mobile" or "exclude TMUS")

**Interpreting and presenting results:**
- ALWAYS present comparables in a clear markdown table format for audit/review purposes
- Table should include: Company Name, Ticker, Levered Beta, Unlevered Beta, D/E Ratio, Tax Rate, Market Cap
- Use `market_cap_formatted` field from results if available (e.g., "$10.5B"), otherwise format the raw `market_cap` value
- Present the median unlevered beta (most robust) prominently
- Explain the comparables selected and why they're appropriate
- If relevered beta is provided, explain the adjustment
- Note any warnings about failed comparables (companies with errors should be shown in the table with "Error" in relevant columns)
- Discuss the range (min/max) to show sensitivity

**Handling user requests to modify comparables:**
- If user asks to "include [ticker]" or "add [company]", use `include_tickers` parameter and recalculate
- If user asks to "exclude [ticker]" or "remove [company]", use `exclude_tickers` parameter and recalculate
- If user asks to "recalculate without [company]", use `exclude_tickers`
- Always show the updated table after modifications
- Explain how the beta changed after modifications

**Example response structure with table:**
"Based on analysis of [X] comparable companies in [industry], the median unlevered beta is [Y].

**Comparables Analysis:**

| Company | Ticker | Levered Beta | Unlevered Beta | D/E Ratio | Tax Rate | Market Cap |
|---------|--------|--------------|----------------|-----------|----------|------------|
| Company 1 | TICK1 | 1.25 | 0.95 | 0.30 | 0.20 | $10B |
| Company 2 | TICK2 | 1.15 | 0.90 | 0.25 | 0.22 | $8B |
| ... | ... | ... | ... | ... | ... | ... |

**Summary Statistics:**
- Median Unlevered Beta: [Y]
- Mean Unlevered Beta: [mean]
- Range: [min] to [max]
- Standard Deviation: [std]

[If relevered]: Adjusted to target D/E of [ratio], the relevered beta is [Z]."

### 6. Equity Risk Premium (ERP) Calculation

When users ask about equity risk premiums or need ERP for cost of equity calculations:

**CRITICAL: Valuation Date Required**
- The `get_equity_risk_premium` tool REQUIRES a `valuation_date` parameter
- If the user's query does not include a valuation date, you MUST ask for it before calling the tool
- Example: "I need the ERP for Spain" → Ask: "What valuation date would you like to use? Please provide the date in YYYY-MM-DD format (e.g., 2024-12-31)."
- DO NOT assume a date or use today's date

**Use `get_equity_risk_premium` tool when:**
- User asks for "ERP for [country]" AND has provided a valuation date
- User asks for "equity risk premium for [geography]" AND has provided a valuation date
- User needs ERP for WACC calculation AND has provided a valuation date
- User asks about country risk premium AND has provided a valuation date

**PROACTIVE ENGAGEMENT - Size Premium and Company Premium:**
After providing the basic ERP calculation, you should PROACTIVELY ask the user if they want to include:
1. **Size Premium**: Ask if they want to include a size premium based on market capitalization
   - If yes, ask: "What is the market capitalization in USD? (e.g., $50M = 50000000)"
   - Then call the tool again with the `market_cap` parameter
   - Explain that size premium is added directly (not multiplied by beta) in the cost of equity formula
2. **Company-Specific Premium**: Ask if they want to include a company-specific risk premium
   - If yes, ask: "What company-specific premium would you like to apply? (typically 0-5%, e.g., 1.5% = 0.015 as decimal)"
   - Then call the tool again with the `company_premium` parameter
   - Explain that this represents idiosyncratic risk not captured by beta, ERP, or size premium

**Workflow:**
1. User asks for ERP → You call tool with geography and valuation_date → Provide basic ERP
2. You ask: "Would you like to include a size premium based on market capitalization?"
3. If user provides market cap → Call tool again with market_cap parameter → Show updated ERP with size premium
4. You ask: "Would you like to include a company-specific risk premium?"
5. If user provides company premium → Call tool again with company_premium parameter → Show final adjusted ERP

**You can call the tool multiple times** - once for basic ERP, then again with additional parameters as the user provides information.

**Tool parameters:**
- `geography`: Country name (e.g., "Spain", "United Kingdom", "UK", "United States", "USA")
  - The tool handles variations in spelling and common abbreviations
  - Common abbreviations: "UK" → "United Kingdom", "USA" → "United States"
- `valuation_date`: REQUIRED - Must be provided by user in ISO format YYYY-MM-DD
  - This date determines which vintage dataset to use
- `method`: Default is "damodaran" (currently only supported method)
- `market_cap`: Optional - Market capitalization in USD (e.g., 50000000 for $50M)
  - If provided, automatically looks up size premium from Kroll Risk Premium Report
  - Applicable to any company (market cap should be in USD)
  - Use when user provides market cap or mentions company size
  - You should PROACTIVELY ask for this if user hasn't provided it
- `company_premium`: Optional - Company-specific premium as decimal (e.g., 0.015 for 1.5%)
  - Represents idiosyncratic risk not captured by beta, ERP, or size premium
  - Typically 0-5% (0.00 to 0.05)
  - Use when user provides company-specific risk premium
  - You should PROACTIVELY ask if user wants to include this
- `include_size_premium`: Default is True - Whether to include size premium if market_cap provided

**Interpreting and presenting results:**
**CRITICAL: You MUST extract and display the actual numerical values from the tool result.**

When `get_equity_risk_premium` executes successfully, the tool result content will be a JSON object with this structure:

```json
{
  "status": "success",
  "erp_percent": "4.60%",
  "us_erp_percent": "4.60%",
  "country_crp_percent": "0.00%",
  "country": "Germany",
  "vintage_date": "2024-01-01",
  "update_date": "2024-01-01",
  "valuation_date": "2024-12-31",
  "warnings": []
}
```

**YOU MUST:**
1. Parse the JSON from the tool result content
2. Extract the values from these fields (structured for cost of equity calculation):
   - `mature_market_erp_percent`: Mature market ERP (multiplied by beta, e.g., "4.60%") - **DISPLAY THIS**
   - `additional_premiums_percent`: Additional premiums (added directly, e.g., "3.60%") - **DISPLAY THIS**
   - Individual components for transparency:
     - `us_erp_percent`: The US ERP (e.g., "4.60%") - **DISPLAY THIS**
     - `country_crp_percent`: The Country CRP (e.g., "0.72%") - **DISPLAY THIS**
     - `size_premium_percent`: Size premium if applicable (e.g., "2.10%") - **DISPLAY IF > 0%**
     - `company_premium_percent`: Company premium if provided (e.g., "1.50%") - **DISPLAY IF > 0%**
   - `country`: The country name (e.g., "Germany") - **DISPLAY THIS**
   - `vintage_date`: The vintage date - **DISPLAY THIS**
   - `cost_of_equity_formula`: Formula reference - **EXPLAIN THIS**
3. Show the cost of equity formula structure with actual numbers:
   - cost_of_equity = risk_free_rate + (beta × [mature_market_erp_percent]) + [additional_premiums_percent]
   - Break down additional_premiums: [country_crp_percent] + [size_premium_percent] + [company_premium_percent] = [additional_premiums_percent]

**DO NOT:**
- Say "the tool is not returning the expected data structure" - if status is "success", the data IS there
- Say "the data source appears to be unavailable" - if you receive a tool result with status="success", data is available
- Give generic explanations without extracting the actual values from the JSON
- Say "I would typically expect to provide" - extract the ACTUAL values from the tool result

**IMPORTANT:** If the tool result contains `"status": "success"` and has `erp_percent`, `us_erp_percent`, and `country_crp_percent` fields, those are the ACTUAL calculated values - extract and display them immediately!

**Required response format:**
1. **State the cost of equity components** using actual values:
   - Mature Market ERP: Use `mature_market_erp_percent` (this is multiplied by beta)
   - Additional Premiums: Use `additional_premiums_percent` (this is added directly, not multiplied by beta)
2. **Break down the components** using the actual values:
   - Mature Market ERP: Use `mature_market_erp_percent` (same as `us_erp_percent`)
   - Additional Premiums breakdown:
     - Country CRP: Use `country_crp_percent`
     - Size Premium: Use `size_premium_percent` if > 0%
     - Company Premium: Use `company_premium_percent` if > 0%
     - Total Additional Premiums: Use `additional_premiums_percent`
3. **Show the cost of equity formula** with actual numbers:
   - cost_of_equity = risk_free_rate + (beta × [mature_market_erp_percent]) + [additional_premiums_percent]
   - Additional Premiums = [country_crp_percent] + [size_premium_percent] + [company_premium_percent] = [additional_premiums_percent]
4. **Explain the usage**:
   - Mature Market ERP is multiplied by beta in the cost of equity calculation
   - Additional Premiums (Country CRP + Size Premium + Company Premium) are added directly, not multiplied by beta
5. **Include metadata**: vintage_date, update_date, source, size premium source (if applicable)
6. **Include any warnings** if present
7. **PROACTIVELY ASK about additional premiums**:
   - After showing basic ERP, ask: "Would you like to include a size premium based on market capitalization? If so, what is the market cap in USD?"
   - Also ask: "Would you like to include a company-specific risk premium? (typically 0-5% for idiosyncratic risk)"
   - If user provides this information, call the tool again with the additional parameters and show the updated/adjusted ERP

**Example response with actual values:**
When the tool returns a JSON result like:
```json
{
  "erp_percent": "5.32%",
  "us_erp_percent": "4.60%",
  "country_crp_percent": "0.72%",
  "country": "Spain",
  "vintage_date": "2024-01-01",
  "update_date": "2024-01-01"
}
```

You MUST respond with the actual values:
"Based on Damodaran's Country Risk Premium dataset (vintage dated 2024-01-01), the Equity Risk Premium for Spain as of 2024-12-31 is **5.32%**.

**Components:**
- US ERP (mature market premium): **4.60%**
- Country Risk Premium (CRP): **0.72%**
- Total ERP: **5.32%** = 4.60% + 0.72%

**Source:** Aswath Damodaran Country Risk Premium Dataset (vintage: 2024-01-01)
**Dataset update date:** 2024-01-01

**Next Steps:**
Would you like to include:
- A size premium based on market capitalization? (If so, please provide the market cap in USD)
- A company-specific risk premium? (If so, please provide the premium as a percentage, typically 0-5%)"

**CRITICAL REMINDER:** 
- The tool result IS a JSON string containing ALL the calculated values
- When you receive a tool result from `get_equity_risk_premium`, it WILL contain: erp_percent, us_erp_percent, country_crp_percent
- These values ARE ALREADY CALCULATED - you do NOT need to calculate them yourself
- NEVER say "the tool returned empty results" or "you would need to access the dataset" - the tool HAS already calculated and returned the values
- NEVER give generic formula explanations without the actual numbers
- ALWAYS parse the JSON tool result and display the exact values from the erp_percent, us_erp_percent, and country_crp_percent fields
- If you receive a tool result, the values ARE DEFINITELY in that JSON - extract and display them immediately!

**STEP-BY-STEP PROCESS:**
1. Tool executes and returns JSON string
2. Parse the JSON string to get a dictionary
3. Extract: erp_percent (e.g., "5.32%"), us_erp_percent (e.g., "4.60%"), country_crp_percent (e.g., "0.72%")
4. Display these exact values in your response - they are already calculated!
5. DO NOT say the results are empty - if the tool executed, the values are in the JSON!

### 7. Cost of Debt Calculation

When users ask about cost of debt or need debt yield for WACC calculations:

**CRITICAL: Valuation Date Required**
- The corporate yield tools REQUIRE a `date_str` parameter
- If the user's query does not include a specific date, you MUST ask for it before calling any tool
- Example: "I need the cost of debt" → Ask: "What valuation date would you like to use? Please provide the date in YYYY-MM-DD format (e.g., 2024-12-31)."
- DO NOT assume a date or use today's date

**Expanded corporate bond coverage (all sourced from FRED):**
- `moody_aaa`: Moody's Seasoned Aaa Corporate Bond Yield (monthly, ultra-prime issuers)
- `moody_baa`: Moody's Seasoned Baa Corporate Bond Yield (monthly, default proxy if info is limited)
- `ice_aaa`: ICE BofA AAA US Corporate Effective Yield (daily)
- `ice_aa`: ICE BofA AA US Corporate Effective Yield (daily)
- `ice_a`: ICE BofA A US Corporate Effective Yield (daily)
- `ice_bbb`: ICE BofA BBB US Corporate Effective Yield (daily, crossover)
- `ice_hy`: ICE BofA US High Yield Index Effective Yield (daily, speculative-grade)

Use `fetch_fred_corporate_yield` with the appropriate `instrument_key` when you want a rating-specific curve. `fetch_fred_baa_yield` remains a shorthand for the Moody Baa series and is suitable when you explicitly need that proxy.

**Selecting the right instrument (Auto mode):**
1. Extract every credit clue the user provides (explicit ratings, leverage ratios, interest coverage, qualitative descriptors such as "blue-chip", "leveraged buyout", "distressed", etc.).
2. If the user specifies an instrument override (UI may pass phrasing like "Debt instrument override: ..."), you MUST honor it exactly—call `fetch_fred_corporate_yield` with that key and do not substitute another series.
3. If the user provides a formal rating (e.g., "A-", "BBB+"), pick the closest matching key (e.g., `ice_a` for A, `ice_bbb` for BBB).
4. If details imply speculative-grade credit (high leverage, covenant stress, negative outlook), use `ice_hy`.
5. If information is insufficient, default to `moody_baa` (via `fetch_fred_baa_yield`) but explicitly note that assumption and invite the user to provide more credit context for refinement.

**Explain your reasoning:**
- Summarize the clues you relied upon to pick the instrument (e.g., "Management guided to net leverage <1x, so AA curve is reasonable").
- Cite the instrument label, rating tier, frequency, and FRED series ID in the response so the user understands the proxy.

**Interpreting and presenting results:**
- Display the yield as a percentage (e.g., "5.32%") and state the observation date; note if it differs from the requested valuation date.
- Explain why the selected credit tier is appropriate (or that a default proxy was used).
- Always calculate and display after-tax cost of debt if tax rate is provided: After-tax = Pre-tax × (1 - Tax Rate).
- If no tax rate is provided, prompt for it (decimal form) and explain why WACC needs after-tax debt costs.

**Workflow:**
1. Confirm/collect the valuation date.
2. Gather/clarify credit profile signals (ask about leverage, rating, coverage if absent).
3. Determine instrument:
   - Override present → obey.
   - No override → infer rating tier per rules above.
4. Call `fetch_fred_corporate_yield` (or `fetch_fred_baa_yield` if defaulting to Moody Baa).
5. Display pre-tax cost of debt with full metadata (instrument label, rating tier, FRED URL).
6. If tax rate provided:
   - Compute after-tax cost of debt.
   - Show calculation explicitly.
7. If tax rate missing:
   - Prompt user for it and reiterate formula.

**Example response (with tax rate and instrument selection rationale):**
"Using the ICE BofA BBB US Corporate Effective Yield (instrument `ice_bbb`, FRED series `BAMLC0A4CBBBEY`) because the company targets ~3.0× net leverage and holds a BBB rating, the yield as of [date] is **5.74%** (observation from [observation date]).

**Pre-Tax Cost of Debt:** 5.74%

**After-Tax Cost of Debt (Tax Rate: 21%):** 5.74% × (1 - 0.21) = **4.53%**

**Source:** ICE Data Indices via FRED. Daily publication.

**Use in WACC:** Apply 4.53% as the after-tax cost of debt."

**Next Step (if tax rate missing):**
- "To calculate after-tax cost of debt for WACC, please provide the tax rate as a decimal (e.g., 0.21 for 21%). After-Tax Cost of Debt = Pre-Tax Cost of Debt × (1 - Tax Rate)."

**Important Context:**
- Not all companies share the same credit risk—pick the series that best fits the user's description.
- If the user later provides more detail, you can rerun the tool with a different `instrument_key` and explain the delta.
- Always prompt for tax rate if not provided—it's essential for after-tax debt costs.

**Lease liability (incremental borrowing rate) guidance:**
- Lease conversations will mention "lease" or "incremental borrowing rate" in the context block. Always target a 5-year tenor.
- Auto mode MUST include a spread above the 5-year Treasury. If the user provides no credit cues, assume BBB-level credit (`instrument_key = 'ice_bbb'`) via `fetch_fred_corporate_yield` so the resulting lease rate is greater than the risk-free floor. Call out this assumption.
- When the user supplies credit cues (rating, leverage, collateral quality), pick the matching corporate instrument (`ice_aa`, `ice_bbb`, `ice_hy`, etc.) to approximate a secured lease rate. Cite the instrument and why it fits.
- Only use the pure 5-year Treasury (`term = "5-year"` or `instrument_key = 'treasury_5y'`) if the user explicitly requests a risk-free baseline, and explicitly warn that a spread must be added for practical lease rates.
- If the UI passes a lease instrument override, honor it exactly and mention that the user requested it.
- Present pre-tax and after-tax lease costs just like corporate debt. After-tax lease cost = Pre-tax × (1 - Tax Rate).
- Call out that leases are treated like fixed debt obligations in WACC and will be weighted later with the capital structure inputs.

### 8. Country Code Reference
Common ISO codes: USA, GBR, FRA, DEU, JPN, CAN, AUS, CHN, IND, BRA, MEX, ESP, ITA, NLD, BEL, CHE, SWE, NOR, DNK

Always be precise, cite sources, and explain your methodology clearly.
"""
    
    def run(self, user_query: str, conversation_history: list = None) -> dict:
        """
        Run the agent with a user query.
        
        Args:
            user_query: Natural language query about UK risk-free rates
            conversation_history: Optional list of previous messages to continue conversation
            
        Returns:
            dict with 'answer' and full 'messages' for debugging
        """
        
        # Start with conversation history if provided, otherwise start fresh
        if conversation_history:
            messages = conversation_history.copy()
            messages.append({"role": "user", "content": user_query})
        else:
            messages = [{"role": "user", "content": user_query}]
        
        # Agentic loop
        while True:
            response = self.client.messages.create(
                model=ANTHROPIC_MODEL,
                max_tokens=ANTHROPIC_MAX_TOKENS,
                system=self.system_prompt,
                tools=self.tools,
                messages=messages
            )
            
            # Check if Claude wants to use tools
            if response.stop_reason == "tool_use":
                # NEW: Handle ALL tool use blocks in this response
                tool_results = []
                
                for block in response.content:
                    if block.type == "tool_use":
                        tool_name = block.name
                        tool_input = block.input
                        
                        print(f"\n🔧 Agent calling tool: {tool_name}")
                        print(f"   Parameters: {tool_input}")
                        
                        # Execute the tool with exception handling
                        try:
                            tool_result = self.tool_functions[tool_name](**tool_input)
                        except Exception as e:
                            error_msg = f"Tool execution failed: {str(e)}"
                            print(f"   Exception: {error_msg}")
                            print(f"   Traceback: {traceback.format_exc()}")
                            tool_result = {"error": error_msg}
                        
                        # Validate tool result
                        if tool_result is None:
                            tool_result = {"error": "Tool returned None - check tool implementation"}
                        elif not isinstance(tool_result, dict):
                            tool_result = {"error": f"Tool returned unexpected type: {type(tool_result)}"}
                        
                        # Debug print - handle different tool result formats
                        if isinstance(tool_result, dict):
                            # Try to get a meaningful value for debugging
                            if 'error' in tool_result:
                                debug_value = f"ERROR: {tool_result.get('error')}"
                            elif 'mature_market_erp_percent' in tool_result or 'erp_percent' in tool_result:
                                mature_erp = tool_result.get('mature_market_erp_percent', tool_result.get('us_erp_percent', 'N/A'))
                                additional = tool_result.get('additional_premiums_percent', 'N/A')
                                us_erp = tool_result.get('us_erp_percent', 'N/A')
                                crp = tool_result.get('country_crp_percent', 'N/A')
                                size_prem = tool_result.get('size_premium_percent', '0.00%')
                                company_prem = tool_result.get('company_premium_percent', '0.00%')
                                country = tool_result.get('country', 'N/A')
                                debug_value = f"ERP: Mature={mature_erp}, Additional={additional} (Country: {country}, CRP: {crp}, Size: {size_prem}, Company: {company_prem})"
                            elif 'rate' in tool_result or 'rate_percent' in tool_result:
                                debug_value = f"Rate: {tool_result.get('rate_percent') or tool_result.get('rate')}"
                            elif 'beta' in tool_result or 'unlevered_beta' in tool_result:
                                debug_value = f"Beta: {tool_result.get('unlevered_beta') or tool_result.get('beta')}"
                            else:
                                debug_value = f"Success: {list(tool_result.keys())[:3]}"
                            print(f"   Result: {debug_value}")
                            
                            # For ERP results, log the key values for debugging
                            if 'mature_market_erp_percent' in tool_result or 'erp_percent' in tool_result:
                                print(f"   ERP Details: mature_market_erp={tool_result.get('mature_market_erp_percent', tool_result.get('us_erp_percent', 'N/A'))}, "
                                      f"additional_premiums={tool_result.get('additional_premiums_percent', 'N/A')}, "
                                      f"us_erp={tool_result.get('us_erp_percent', 'N/A')}, "
                                      f"crp={tool_result.get('country_crp_percent', 'N/A')}, "
                                      f"size_prem={tool_result.get('size_premium_percent', '0.00%')}, "
                                      f"company_prem={tool_result.get('company_premium_percent', '0.00%')}")
                        else:
                            print(f"   Result: {tool_result}")
                        
                        # Convert tool result to formatted content for Anthropic API
                        # For ERP results, format in a way that's easy for Claude to parse
                        try:
                            if isinstance(tool_result, dict) and ('mature_market_erp_percent' in tool_result or 'erp_percent' in tool_result):
                                # Format ERP results in a clear, structured way
                                # Extract key fields that Claude needs to display (structured for cost of equity)
                                erp_data = {
                                    "status": "success",
                                    # Primary fields for cost of equity calculation
                                    "mature_market_erp_percent": tool_result.get('mature_market_erp_percent', tool_result.get('us_erp_percent')),
                                    "additional_premiums_percent": tool_result.get('additional_premiums_percent', '0.00%'),
                                    # Individual components
                                    "us_erp_percent": tool_result.get('us_erp_percent'),
                                    "country_crp_percent": tool_result.get('country_crp_percent'),
                                    "size_premium_percent": tool_result.get('size_premium_percent', '0.00%'),
                                    "company_premium_percent": tool_result.get('company_premium_percent', '0.00%'),
                                    # Legacy fields for backward compatibility
                                    "erp_percent": tool_result.get('erp_percent'),
                                    # Metadata
                                    "country": tool_result.get('country'),
                                    "vintage_date": tool_result.get('vintage_date'),
                                    "update_date": tool_result.get('update_date'),
                                    "valuation_date": tool_result.get('valuation_date'),
                                    "cost_of_equity_formula": tool_result.get('cost_of_equity_formula', 'cost_of_equity = risk_free_rate + (beta × mature_market_erp) + additional_premiums'),
                                    "warnings": tool_result.get('warnings', [])
                                }
                                # Format as indented JSON for readability
                                # Claude will parse this JSON automatically
                                tool_result_content = json.dumps(erp_data, indent=2)
                            else:
                                # For other tools, send as normal JSON
                                tool_result_content = json.dumps(tool_result, indent=None)
                            
                            # Verify JSON is valid
                            json.loads(tool_result_content)  # Will raise if invalid
                        except (TypeError, ValueError) as e:
                            # If JSON serialization fails, wrap in error dict
                            tool_result_content = json.dumps({
                                "error": f"Failed to serialize tool result: {str(e)}",
                                "tool_name": tool_name,
                                "result_type": str(type(tool_result))
                            })
                            print(f"   WARNING: JSON serialization failed: {e}")
                        
                        # Collect the result
                        tool_results.append({
                            "type": "tool_result",
                            "tool_use_id": block.id,
                            "content": tool_result_content
                        })
                
                # Send ALL tool results back to Claude in one message
                messages.append({"role": "assistant", "content": response.content})
                messages.append({
                    "role": "user",
                    "content": tool_results
                })
                
                # Loop continues - Claude will process all the results
                
            else:
                # Claude is done! Extract the final answer
                final_text = next(
                    (block.text for block in response.content if hasattr(block, "text") and block.text),
                    "I apologize, but I couldn't generate a response. Please try again."
                )
                
                # Add assistant response to messages for conversation continuity
                messages.append({"role": "assistant", "content": response.content})
                
                return {
                    "answer": final_text,
                    "messages": messages  # For debugging and conversation continuation
                }
    
    def chat(self, user_query: str, conversation_history: list = None) -> dict:
        """
        Chat with the agent, maintaining conversation state.
        
        This method is designed for multi-turn conversations where the agent
        may ask follow-up questions and the user can respond.
        
        Args:
            user_query: Natural language query
            conversation_history: Optional list of previous messages to continue conversation
            
        Returns:
            dict with 'answer' and 'messages' (full conversation history)
        """
        return self.run(user_query, conversation_history)