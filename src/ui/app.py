"""
Gradio UI for Risk-Free Rate Agent
Web interface for querying UK gilts and US Treasuries with conversational chat interface.
"""

from typing import Optional, Dict, Any, List

import gradio as gr
from dotenv import load_dotenv
from pathlib import Path

load_dotenv()

from src.agents.risk_free_rate_agent import ValuationAgent
from src.agents.wacc_agent import WACCAgent
from src.config.settings import ERP_DATA_DIR
from src.data.corporate_yield_series import (
    CORPORATE_YIELD_SERIES_BY_KEY,
    CORPORATE_YIELD_SERIES_BY_LABEL,
    DEFAULT_CORPORATE_YIELD_LABEL,
    DEFAULT_LEASE_YIELD_LABEL,
    LEASE_RISK_FREE_LABEL,
    DEBT_INSTRUMENT_CHOICES,
    LEASE_INSTRUMENT_CHOICES,
    INSTRUMENT_AUTO_LABEL,
    build_corporate_yield_helper_markdown,
    build_lease_instrument_helper_markdown,
    label_to_corporate_series_key,
)
from src.services.wacc_builder import WACCInputs, WACCSummary, run_wacc_pipeline
# Log data directory locations at startup
print("=" * 60)
print("Initializing Valuation Agent")
print("=" * 60)
print(f"ERP Data Directory: {ERP_DATA_DIR}")
print(f"ERP Data Directory (absolute): {ERP_DATA_DIR.resolve()}")
print(f"ERP Data Directory exists: {ERP_DATA_DIR.exists()}")
if ERP_DATA_DIR.exists():
    excel_files = list(ERP_DATA_DIR.glob("*.xlsx"))
    print(f"Found {len(excel_files)} Excel file(s):")
    for f in sorted(excel_files):
        print(f"  - {f.name}")
else:
    print("WARNING: ERP Data Directory does not exist!")
print("=" * 60)

# Debt instrument helper content
DEBT_INSTRUMENT_HELP_MD = build_corporate_yield_helper_markdown()
LEASE_INSTRUMENT_HELP_MD = build_lease_instrument_helper_markdown()

# Initialize the agent once (reused for all queries)
agent = ValuationAgent()
wacc_agent = WACCAgent()

WACC_STEP_ORDER = [
    "risk_free",
    "erp",
    "beta",
    "cost_of_debt",
    "lease_cost",
    "capital_structure",
]

WACC_STEP_LABELS = {
    "risk_free": "Risk-Free Rate",
    "erp": "Equity Risk Premium",
    "beta": "Beta Analysis",
    "cost_of_debt": "Cost of Debt",
    "lease_cost": "Lease Cost",
    "capital_structure": "Capital Structure",
}

WACC_STEP_DESCRIPTIONS = {
    "risk_free": "Fetch government bond yields or ICOC adjustment.",
    "erp": "Pull mature market ERP, country risk, and size premiums.",
    "beta": "Select comparables, compute unlevered / relevered betas.",
    "cost_of_debt": "Estimate corporate debt cost, including after-tax.",
    "lease_cost": "Estimate incremental borrowing rate for leases.",
    "capital_structure": "Recommend target debt / equity / lease mix.",
}

DEFAULT_WACC_PROGRESS = (
    "### WACC Run Progress\n\n"
    "_Provide valuation date, geography, and industry to begin a run._"
)

DEFAULT_WACC_REPORT = (
    "### WACC Summary\n\n"
    "_No completed WACC run yet. Send a request with valuation details to generate a full report._"
)

WACC_STEP_DEFAULT_MARKDOWN = {
    step: (
        f"#### {WACC_STEP_LABELS.get(step, step.title())}\n\n"
        "_No result yet. Run this component to see details._"
    )
    for step in WACC_STEP_ORDER
}


def init_wacc_session_state() -> Dict[str, Any]:
    return {
        "steps": {step: {"status": "pending", "message": ""} for step in WACC_STEP_ORDER},
        "latest_summary": None,
        "latest_report_md": DEFAULT_WACC_REPORT,
        "step_markdown": dict(WACC_STEP_DEFAULT_MARKDOWN),
    }


def build_comparables_markdown(comparables: List[Dict[str, Any]]) -> str:
    if not comparables:
        return "I didn't capture a comparable set for this beta run."
    lines = [
        "| Company | Ticker | Levered β | Unlevered β | D/E | Market Cap |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for comp in comparables:
        lines.append(
            f"| {comp.get('name', 'N/A')} | "
            f"{comp.get('ticker', 'N/A')} | "
            f"{comp.get('levered_beta', 'N/A')} | "
            f"{comp.get('unlevered_beta', 'N/A')} | "
            f"{comp.get('debt_to_equity', 'N/A')} | "
            f"{comp.get('market_cap_formatted', 'N/A')} |"
        )
    return "\n".join(lines)


def get_step_markdown_list(state: Dict[str, Any]) -> List[str]:
    step_md = state.get("step_markdown") or WACC_STEP_DEFAULT_MARKDOWN
    return [
        step_md.get(step, WACC_STEP_DEFAULT_MARKDOWN[step])
        for step in WACC_STEP_ORDER
    ]


def format_wacc_step_message(summary: WACCSummary, step_key: str) -> Optional[str]:
    component = getattr(summary, step_key, None)
    if not component:
        return None

    label = WACC_STEP_LABELS.get(step_key, step_key.title())
    data = component.data
    lines = [f"**{label}**"]

    if step_key == "risk_free":
        lines.append(
            f"- Rate: {format_percent(data.get('rate_percent'))} ({data.get('description')})"
        )
    elif step_key == "erp":
        lines.append(
            f"- Mature Market ERP: {format_percent(data.get('mature_market_percent'))}"
        )
        lines.append(
            f"- Country Risk Premium: {format_percent(data.get('country_risk_percent'))}"
        )
        lines.append(
            f"- Size Premium: {format_percent(data.get('size_premium_percent'))}"
        )
        lines.append(
            f"- Company Premium: {format_percent(data.get('company_premium_percent'))}"
        )
    elif step_key == "beta":
        lines.append(f"- Unlevered Beta: {data.get('unlevered', 'N/A')}")
        lines.append(f"- Relevered Beta: {data.get('relevered', 'N/A')}")
        lines.append(f"- Target D/E: {data.get('target_d_to_e', 'N/A')}")
    elif step_key == "cost_of_debt":
        lines.append(
            f"- Pre-Tax: {format_percent(data.get('pre_tax_percent'))} ({data.get('instrument')})"
        )
        lines.append(f"- After-Tax: {format_percent(data.get('after_tax_percent'))}")
    elif step_key == "lease_cost":
        lines.append(f"- Pre-Tax: {format_percent(data.get('pre_tax_percent'))}")
        lines.append(f"- After-Tax: {format_percent(data.get('after_tax_percent'))}")
        lines.append(
            f"- Lease Share of Debt: {format_percent(data.get('lease_share_percent'))}"
        )
    elif step_key == "capital_structure":
        lines.append(f"- Equity Weight: {format_percent(data.get('equity_percent'))}")
        lines.append(f"- Debt Weight: {format_percent(data.get('debt_percent'))}")
        lines.append(f"- Lease Weight: {format_percent(data.get('lease_percent'))}")

    warnings = component.warnings or []
    if warnings:
        lines.append("")
        lines.extend(f"⚠️ {warning}" for warning in warnings)

    return "\n".join(lines)


def build_wacc_progress_markdown(state: Dict[str, Any]) -> str:
    summary: Optional[WACCSummary] = state.get("latest_summary")
    if not summary:
        lines = ["### WACC Run Progress", ""]
        for step in WACC_STEP_ORDER:
            status = state["steps"].get(step, {}).get("status", "pending")
            emoji = "✅" if status == "done" else "⏳"
            lines.append(f"{emoji} **{WACC_STEP_LABELS.get(step, step.title())}** – {WACC_STEP_DESCRIPTIONS[step]}")
        return "\n".join(lines)

    lines = ["### WACC Run Progress", ""]
    for step in WACC_STEP_ORDER:
        component = getattr(summary, step, None)
        if component:
            emoji = "✅"
            detail = ""
            if step == "risk_free":
                detail = format_percent(component.data.get("rate_percent"))
            elif step == "erp":
                detail = format_percent(component.data.get("mature_market_percent"))
            elif step == "beta":
                detail = component.data.get("relevered", "N/A")
            elif step == "cost_of_debt":
                detail = format_percent(component.data.get("after_tax_percent"))
            elif step == "lease_cost":
                detail = format_percent(component.data.get("after_tax_percent"))
            elif step == "capital_structure":
                detail = format_percent(component.data.get("equity_percent"))
            lines.append(
                f"{emoji} **{WACC_STEP_LABELS.get(step, step.title())}** – {detail}"
            )
        else:
            lines.append(f"⚠️ **{WACC_STEP_LABELS.get(step, step.title())}** – pending")
    return "\n".join(lines)


def render_wacc_report(summary: WACCSummary) -> str:
    lines = [
        f"# WACC Summary ({summary.inputs.valuation_date})",
        f"*Geography: {summary.inputs.geography} · Industry: {summary.inputs.industry}*",
        "",
    ]

    if summary.risk_free:
        data = summary.risk_free.data
        lines.append("## Step 1: Risk-Free Rate")
        lines.append(
            f"- **Rate:** {format_percent(data.get('rate_percent'))} ({data.get('description')})"
        )
        lines.append("")

    if summary.erp:
        d = summary.erp.data
        lines.append("## Step 2: Equity Risk Premium")
        lines.append(
            "| Component | Rate |\n| --- | --- |\n"
            f"| Mature Market ERP | {format_percent(d.get('mature_market_percent'))} |\n"
            f"| Country Risk Premium | {format_percent(d.get('country_risk_percent'))} |\n"
            f"| Size Premium | {format_percent(d.get('size_premium_percent'))} |\n"
            f"| Company Premium | {format_percent(d.get('company_premium_percent'))} |\n"
            f"| Additional Premiums | {format_percent(d.get('additional_premiums_percent'))} |"
        )
        lines.append("")

    if summary.beta:
        d = summary.beta.data
        lines.append("## Step 3: Beta Analysis")
        lines.append(
            f"- **Unlevered Beta:** {d.get('unlevered')}\n"
            f"- **Relevered Beta:** {d.get('relevered')} (target D/E {d.get('target_d_to_e')})\n"
            f"- **Comparable Count:** {d.get('comp_count')}"
                )
        lines.append("")

    if summary.cost_of_debt:
        d = summary.cost_of_debt.data
        lines.append("## Step 4: Cost of Debt")
        lines.append(
            f"- **Instrument:** {d.get('instrument')}\n"
            f"- **Pre-Tax Rate:** {format_percent(d.get('pre_tax_percent'))}\n"
            f"- **After-Tax Rate:** {format_percent(d.get('after_tax_percent'))}"
        )
        lines.append("")

    if summary.lease_cost:
        d = summary.lease_cost.data
        lines.append("## Step 5: Lease Cost")
        lines.append(
            f"- **Pre-Tax Lease Rate:** {format_percent(d.get('pre_tax_percent'))}\n"
            f"- **After-Tax Lease Rate:** {format_percent(d.get('after_tax_percent'))}\n"
            f"- **Lease Share of Debt:** {format_percent(d.get('lease_share_percent'))}"
        )
        lines.append("")

    if summary.capital_structure:
        d = summary.capital_structure.data
        lines.append("## Step 6: Capital Structure")
        lines.append(
            "| Component | Weight |\n| --- | --- |\n"
            f"| Equity | {format_percent(d.get('equity_percent'))} |\n"
            f"| Corporate Debt | {format_percent(d.get('debt_percent'))} |\n"
            f"| Leases | {format_percent(d.get('lease_percent'))} |"
        )
        lines.append("")

    if summary.cost_of_equity and summary.final_wacc:
        ce = summary.cost_of_equity
        final = summary.final_wacc
        lines.append("## Step 7: Final WACC")
        lines.append(
            f"- **Cost of Equity:** {format_percent(ce.get('percent'))} "
            f"(Risk-free {format_percent(ce.get('risk_free_percent'))} + "
            f"Beta {ce.get('beta')} × Mature ERP {format_percent(ce.get('mature_market_erp_percent'))} "
            f"+ Additional {format_percent(ce.get('additional_premiums_percent'))})"
        )
        lines.append(f"- **WACC:** {format_percent(final.get('percent'))}")
        lines.append("")

    if summary.notes:
        lines.append("### Notes / Warnings")
        for note in summary.notes:
            lines.append(f"- {note}")

    return "\n".join(lines)


def wacc_assistant_chat(message, history, wacc_state, conversation_state):
    state = wacc_state or init_wacc_session_state()
    history = history or []
    conversation_history = conversation_state or []
    user_message = (message or "").strip()

    if not user_message:
        progress_md = build_wacc_progress_markdown(state)
        return (
            history,
            "",
            state,
            conversation_history,
            progress_md,
            state.get("latest_report_md", DEFAULT_WACC_REPORT),
            *get_step_markdown_list(state),
        )

    history.append({"role": "user", "content": user_message})

    try:
        agent_result = wacc_agent.chat(user_message, conversation_history)
        assistant_reply = agent_result.get("answer", "")
        conversation_history = agent_result.get("messages", conversation_history)
        if assistant_reply:
            history.append({"role": "assistant", "content": assistant_reply})

        summary: Optional[WACCSummary] = agent_result.get("summary")
        if summary:
            state["latest_summary"] = summary
            for step in WACC_STEP_ORDER:
                msg = format_wacc_step_message(summary, step)
                if msg:
                    state["steps"][step] = {"status": "done", "message": msg}
                else:
                    state["steps"][step] = {
                        "status": "pending",
                        "message": WACC_STEP_DEFAULT_MARKDOWN[step],
                    }
            state["step_markdown"] = {
                step: state["steps"][step]["message"] for step in WACC_STEP_ORDER
            }
            state["latest_report_md"] = render_wacc_report(summary)

        progress_md = build_wacc_progress_markdown(state)
        return (
            history,
            "",
            state,
            conversation_history,
            progress_md,
            state.get("latest_report_md", DEFAULT_WACC_REPORT),
            *get_step_markdown_list(state),
        )
    except Exception as exc:
        error_msg = f"❌ **WACC agent error:** {exc}"
        history.append({"role": "assistant", "content": error_msg})
        progress_md = build_wacc_progress_markdown(state)
        return (
            history,
            "",
            state,
            conversation_history,
            progress_md,
            state.get("latest_report_md", DEFAULT_WACC_REPORT),
            *get_step_markdown_list(state),
        )


def reset_wacc_assistant():
    return (
        [],
        "",
        init_wacc_session_state(),
        [],
        DEFAULT_WACC_PROGRESS,
        DEFAULT_WACC_REPORT,
        *[WACC_STEP_DEFAULT_MARKDOWN[step] for step in WACC_STEP_ORDER],
    )


def normalize_override(value):
    """Normalize optional numeric overrides (treat None/empty as None)."""
    if value in ("", None):
        return None
    return value


def format_percent(value):
    if value is None:
        return "N/A"
    try:
        return f"{float(value):.2f}%"
    except (TypeError, ValueError):
        return str(value)


def chat_with_agent(
    message,
    history,
    conversation_state,
    market_choice,
    force_icoc,
    context,
    market_cap=None,
    company_premium=None,
    tax_rate=None,
    debt_instrument_override=None,
    target_debt_ratio_override=None,
    lease_split_ratio_override=None,
    target_equity_ratio_override=None,
):
    """
    Handle chat interaction with the agent, maintaining conversation state.
    
    Args:
        message: User's message
        history: Gradio chat history (list of message dicts with 'role' and 'content')
        conversation_state: Internal conversation state (list of Anthropic messages)
        market_choice: User-selected market preference
        force_icoc: If True, force use of ICOC approach
        context: "risk_free", "beta", "debt", or "erp" to guide prompt augmentation
        market_cap: Optional market capitalization in USD (for ERP size premium)
        company_premium: Optional company-specific premium as percentage (for ERP)
        tax_rate: Optional tax rate as decimal (for after-tax calculations)
        debt_instrument_override: Optional dropdown-selected yield/lease instrument label
        target_debt_ratio_override: Optional manual percentage supplied in capital structure tab
        lease_split_ratio_override: Optional manual lease % of total debt
        target_equity_ratio_override: Optional manual equity percentage
        
    Returns:
        Updated chat history, empty message, updated conversation state
    """
    if not message or not message.strip():
        return history, "", conversation_state
    
    # Craft the question with context
    crafted_question = message.strip()
    
    if context == "risk_free":
        if market_choice and market_choice != "Auto (let agent decide)":
            crafted_question = (
                f"{crafted_question}\n\n"
                f"Market preference: {market_choice}."
            )
        
        if force_icoc:
            crafted_question = (
                f"{crafted_question.strip()}\n\n"
                "IMPORTANT: Use the International Cost of Capital (ICOC) approach even if direct market data is available. "
                "Fetch US Treasury yield and apply inflation differential adjustment."
            )
    elif context == "beta":
        crafted_question = (
            f"{crafted_question}\n\n"
            "Context: This is an industry beta calculation request. "
            "Use the calculate_industry_beta tool to select appropriate comparables and return full beta analysis."
        )
    elif context == "debt":
        crafted_question = (
            f"{crafted_question}\n\n"
            "Context: This is a cost of debt calculation request. "
            "Use the fetch_fred_baa_yield tool to retrieve Moody's Seasoned BAA Corporate Bond Yield from FRED. "
            "This represents the pre-tax cost of debt, commonly used as a proxy for companies with BAA credit rating. "
            "Explain that BAA data is published monthly and note the observation date. "
            "Calculate and provide the after-tax cost of debt if a tax rate is provided. "
            "If no tax rate is provided in the user's message, prompt the user to provide the tax rate (as a decimal, e.g., 0.21 for 21%) to calculate after-tax cost of debt."
        )
        
        # Add tax rate to the prompt if provided
        if tax_rate is not None and tax_rate > 0:
            crafted_question += (
                f"\n\nAdditional context: Tax rate is {tax_rate} ({tax_rate * 100:.1f}%). "
                "Please calculate the after-tax cost of debt using this tax rate: "
                "After-Tax Cost of Debt = Pre-Tax Cost of Debt × (1 - Tax Rate). "
                "Display both pre-tax and after-tax cost of debt in your response."
            )
        # Debt instrument override handling
        if debt_instrument_override and debt_instrument_override != INSTRUMENT_AUTO_LABEL:
            instrument_key = label_to_corporate_series_key(debt_instrument_override)
            if instrument_key:
                instrument_meta = CORPORATE_YIELD_SERIES_BY_KEY.get(instrument_key, {})
                crafted_question += (
                    f"\n\nUser override: Use the corporate yield instrument `{instrument_key}` "
                    f"({instrument_meta.get('label', debt_instrument_override)}) when calling "
                    "fetch_fred_corporate_yield. Do not substitute another series."
                )
            else:
                crafted_question += (
                    f"\n\nUser override: Use the corporate yield instrument labeled "
                    f"'{debt_instrument_override}'."
                )
        else:
            crafted_question += (
                "\n\nAuto-select the closest corporate yield series by evaluating the credit"
                " information in this conversation. If insufficient information is available,"
                f" default to {DEFAULT_CORPORATE_YIELD_LABEL}."
            )
    elif context == "lease":
        crafted_question = (
            f"{crafted_question}\n\n"
            "Context: This is a lease liability cost calculation request. "
            "Estimate the incremental borrowing rate for lease obligations, anchoring to a 5-year term."
            " Use FRED instruments (5-year Treasury and/or corporate yield proxies) to benchmark the rate."
            " Explain that lease liabilities are treated as debt-like cash flows."
            " Display both pre-tax and after-tax lease costs if tax rate is provided."
        )

        if tax_rate is not None and tax_rate > 0:
            crafted_question += (
                f"\n\nAdditional context: Tax rate is {tax_rate} ({tax_rate * 100:.1f}%). "
                "Please calculate the after-tax lease cost: After-Tax Lease Cost = Pre-Tax Lease Cost × (1 - Tax Rate). "
                "Display both values."
            )

        if debt_instrument_override and debt_instrument_override != INSTRUMENT_AUTO_LABEL:
            instrument_key = label_to_corporate_series_key(debt_instrument_override)
            if instrument_key:
                instrument_meta = CORPORATE_YIELD_SERIES_BY_KEY.get(instrument_key, {})
                crafted_question += (
                    f"\n\nUser override: Use the lease instrument `{instrument_key}` "
                    f"({instrument_meta.get('label', debt_instrument_override)}). "
                    "If this is the 5-year Treasury, treat it as the incremental borrowing rate."
                )
        else:
            crafted_question += (
                "\n\nAuto-select the closest lease instrument by evaluating credit quality and desired tenor. "
                f"Always include a credit spread—if the user provides no credit cues, assume a BBB-level lease proxy "
                f"({DEFAULT_LEASE_YIELD_LABEL}) so the rate exceeds the {LEASE_RISK_FREE_LABEL}. "
                f"Only use {LEASE_RISK_FREE_LABEL} when the user explicitly selects it or requests a risk-free floor, "
                "and note that a spread must be added for a realistic lease rate."
            )
    elif context == "capital_structure":
        crafted_question = (
            f"{crafted_question}\n\n"
            "Context: Determine a target capital structure (debt, lease share, equity) for WACC usage. "
            "Leverage comparable companies (especially those used in recent beta analyses) to infer market leverage, "
            "then adjust to the subject company. Report debt %, equity %, and the % of debt attributable to leases."
            " Highlight how the structure will be used both for beta relevering and WACC weighting."
            " Only cite manual overrides if the user actually supplied them—treat blank fields as 'not provided'."
        )

        if target_debt_ratio_override is not None:
            crafted_question += (
                f"\n\nUser override: Target debt/total capital = {target_debt_ratio_override}%."
            )
        if lease_split_ratio_override is not None:
            crafted_question += (
                f"\nUser override: Lease share of debt = {lease_split_ratio_override}%."
            )
        if target_equity_ratio_override is not None:
            crafted_question += (
                f"\nUser override: Target equity/total capital = {target_equity_ratio_override}%."
            )

        crafted_question += (
            "\n\nIf prior beta analysis is available in this conversation, you may reference it—but only if it exists."
            " Otherwise, treat this as a standalone capital-structure task: gather or infer comparables, provide net leverage stats, and support your recommendation without assuming a beta run was performed."
            " When a comparable has negative net debt (net cash), set its debt weight contribution to 0 and explain the adjustment."
            " Ensure debt + equity sums to 100% (after rounding) and clarify any assumptions you make."
            " For lease share, either cite actual data (e.g., IFRS lease liabilities / total debt) or explicitly ask the user for guidance—avoid presenting wide generic ranges without data."
            )
    elif context == "erp":
        crafted_question = (
            f"{crafted_question}\n\n"
            "Context: This is an equity risk premium (ERP) calculation request. "
            "Use the get_equity_risk_premium tool to retrieve ERP components for cost of equity calculation. "
            "The tool returns: mature_market_erp (multiplied by beta) and additional_premiums (added directly). "
            "Always explain the cost of equity formula: cost_of_equity = risk_free_rate + (beta × mature_market_erp) + additional_premiums."
        )
        
        # Add market cap and company premium to the prompt if provided
        if market_cap is not None and market_cap > 0:
            crafted_question += (
                f"\n\nAdditional context: Market capitalization is ${market_cap:,.0f} USD. "
                "Please include the market_cap parameter when calling get_equity_risk_premium to calculate size premium."
            )
        
        if company_premium is not None and company_premium > 0:
            # Convert percentage to decimal for the tool
            company_premium_decimal = company_premium / 100
            crafted_question += (
                f"\n\nAdditional context: Company-specific premium is {company_premium}% ({company_premium_decimal} as decimal). "
                "Please include the company_premium parameter when calling get_equity_risk_premium."
            )
    
    try:
        # Add user message to chat history (messages format)
        history.append({"role": "user", "content": message})
        
        # Get response from agent with conversation history
        result = agent.chat(crafted_question, conversation_state)
        
        # Update conversation state
        conversation_state = result["messages"]
        
        # Extract assistant response
        answer = result["answer"]
        
        # Add assistant response to chat history (messages format)
        history.append({"role": "assistant", "content": answer})
        
        return history, "", conversation_state
        
    except Exception as e:
        error_msg = f"❌ **Error:** {str(e)}\n\nPlease try rephrasing your question."
        # Add error response as assistant message (user message was already added)
        history.append({"role": "assistant", "content": error_msg})
        return history, "", conversation_state


def clear_conversation():
    """Clear the conversation and reset state."""
    return [], []


# Build the Gradio interface
with gr.Blocks(title="Valuation Agent", theme=gr.themes.Soft()) as demo:
    
    gr.Markdown("""
    # 🏦 Valuation Agent
    
    **AI-powered assistant for risk-free rates, beta calculations, cost of debt, and ERP**
    
    **Risk-Free Rates:**
    Ask questions about government bond yields for any country and date. The agent automatically:
    - **Primary method**: Fetches direct market data (Bank of England, FRED, etc.)
    - **Fallback method**: Uses International Cost of Capital (ICOC) when direct data is unavailable
    
    **Beta Calculations:**
    Calculate industry betas using LLM-selected comparable companies. The agent intelligently:
    - Selects 5-8 appropriate comparables based on industry and geography
    - Calculates unlevered betas from historical price data
    - Optionally relevers to target debt-to-equity ratios
    
    **Cost of Debt:**
    Get corporate bond yields for cost of debt calculations. The agent:
    - Fetches Moody's Seasoned BAA Corporate Bond Yield from FRED
    - Provides pre-tax cost of debt suitable for WACC calculations
    - Explains after-tax adjustments using tax rates
    
    **Equity Risk Premium (ERP):**
    Get equity risk premiums for any country using Damodaran's country risk premium dataset. The agent:
    - Automatically selects the appropriate vintage dataset based on valuation date
    - Calculates ERP = US ERP + Country Risk Premium (CRP)
    - Handles country name variations and abbreviations
    - Provides comprehensive breakdown of components
    
    Supports cross-border valuations with inflation-adjusted rates, comprehensive beta analysis, cost of debt, and country-specific ERP calculations. 
    Provides professional explanations suitable for WACC calculations and DCF valuations.
    
    ---
    """)
    
    wacc_assistant_state = gr.State(init_wacc_session_state())
    wacc_conversation_state = gr.State([])
    
    risk_context = gr.State("risk_free")
    beta_context = gr.State("beta")
    debt_context = gr.State("debt")
    erp_context = gr.State("erp")
    lease_context = gr.State("lease")
    capital_structure_context = gr.State("capital_structure")
    
    with gr.Tabs():
        with gr.Tab("WACC Assistant"):
            with gr.Row():
                with gr.Column(scale=2):
                    wacc_assistant_chatbot = gr.Chatbot(
                        label="Conversation",
                        height=520,
                        show_copy_button=True,
                        type="messages"
                    )
                    wacc_assistant_msg = gr.Textbox(
                        label="Your Prompt",
                        placeholder="e.g., Build a full WACC for a UK grocery retailer as of 2024-12-31.",
                        lines=3,
                        scale=4
                    )
                    with gr.Row():
                        wacc_assistant_send = gr.Button("Send", variant="primary", scale=1)
                        wacc_assistant_reset = gr.Button("Reset Session", variant="secondary", scale=1)
                    gr.Markdown(
                        "Tip: Provide valuation date, geography, industry, and any overrides (e.g., "
                        "`Tax Rate: 25%`). The assistant will run each component sequentially."
                    )
                with gr.Column(scale=1):
                    wacc_progress_md = gr.Markdown(DEFAULT_WACC_PROGRESS)
                    wacc_report_md = gr.Markdown(DEFAULT_WACC_REPORT)

        with gr.Tab("Risk-Free Rates"):
            with gr.Row():
                with gr.Column(scale=2):
                    # Chat interface
                    risk_free_chatbot = gr.Chatbot(
                        label="Conversation",
                        height=500,
                        show_copy_button=True,
                        type="messages"
                    )
                    
                    risk_free_msg = gr.Textbox(
                        label="Your Message",
                        placeholder="e.g., What's the UK 10-year gilt yield for March 15, 2024?",
                        lines=2,
                        scale=4
                    )
                    
                    with gr.Row():
                        risk_free_submit_btn = gr.Button("Send", variant="primary", scale=1)
                        risk_free_clear_btn = gr.Button("Clear Conversation", variant="secondary", scale=1)
                    
                    # Options
                    market_dropdown = gr.Dropdown(
                        label="Market (optional)",
                        choices=[
                            "Auto (let agent decide)",
                            "United Kingdom",
                            "United States",
                            "France",
                            "Germany",
                            "Other"
                        ],
                        value="Auto (let agent decide)",
                        info="Helps agent understand context, but agent will determine best approach"
                    )
                    
                    with gr.Accordion("Advanced Options", open=False):
                        force_icoc_checkbox = gr.Checkbox(
                            label="Force International Cost of Capital (ICOC) approach",
                            value=False,
                            info="Use US Treasury + inflation differential even if direct market data is available. Useful for consistency across valuations."
                        )
                    
                    # Clickable examples for Risk-Free Rates
                    risk_free_examples = gr.Examples(
                        examples=[
                            ["What's the UK 10-year gilt yield for March 15, 2024?"],
                            ["I need the 20-year gilt yield for a valuation as of January 15, 2024"],
                            ["What's the US 10-year Treasury yield as of March 15, 2024?"],
                            ["I'm a US investor valuing French cash flows as of December 31, 2024. What risk-free rate should I use?"],
                            ["What's the UK risk-free rate for December 31, 2024?"],
                            ["I need the US Treasury yield for a valuation as of June 30, 2024"],
                        ],
                        inputs=risk_free_msg,
                        label="Click an example to try it:"
                    )
                
                with gr.Column(scale=1):
                    risk_free_latest_md = gr.Markdown(WACC_STEP_DEFAULT_MARKDOWN["risk_free"])
                    gr.Markdown("""
                    ### 💡 Tips
                    
                    **Conversational Interface:**
                    - You can have a back-and-forth conversation with the agent
                    - If the agent asks for more information, just respond in the chat
                    - The agent remembers the full conversation context
                    
                    **Example Flow:**
                    1. You: "I need the UK risk-free rate"
                    2. Agent: "What date would you like?"
                    3. You: "March 15, 2024"
                    4. Agent: [Provides the rate]
                    """)
            
            # Conversation state (internal Anthropic message format)
            risk_free_conversation_state = gr.State([])
            
            # Event handlers
            risk_free_submit_btn.click(
                fn=chat_with_agent,
                inputs=[
                    risk_free_msg,
                    risk_free_chatbot,
                    risk_free_conversation_state,
                    market_dropdown,
                    force_icoc_checkbox,
                    risk_context
                ],
                outputs=[risk_free_chatbot, risk_free_msg, risk_free_conversation_state]
            )
            
            risk_free_msg.submit(
                fn=chat_with_agent,
                inputs=[
                    risk_free_msg,
                    risk_free_chatbot,
                    risk_free_conversation_state,
                    market_dropdown,
                    force_icoc_checkbox,
                    risk_context
                ],
                outputs=[risk_free_chatbot, risk_free_msg, risk_free_conversation_state]
            )
            
            risk_free_clear_btn.click(
                fn=clear_conversation,
                inputs=None,
                outputs=[risk_free_chatbot, risk_free_conversation_state]
            )
        
        with gr.Tab("Beta Calculations"):
            with gr.Row():
                with gr.Column(scale=2):
                    # Chat interface
                    beta_chatbot = gr.Chatbot(
                        label="Conversation",
                        height=500,
                        show_copy_button=True,
                        type="messages"
                    )
                    
                    beta_msg = gr.Textbox(
                        label="Your Message",
                        placeholder="e.g., I need the industry beta for European retail companies for my WACC calculation.",
                        lines=2,
                        scale=4
                    )
                    
                    with gr.Row():
                        beta_submit_btn = gr.Button("Send", variant="primary", scale=1)
                        beta_clear_btn = gr.Button("Clear Conversation", variant="secondary", scale=1)
                    
                    # Clickable examples for Beta Calculations
                    beta_examples = gr.Examples(
                        examples=[
                            ["What's the beta for UK telecom companies as of December 31, 2024?"],
                            ["Calculate the beta for US software companies as of December 31, 2024, relevered to a debt-to-equity ratio of 0.3"],
                            ["I need the industry beta for European retail companies for my WACC calculation as of December 31, 2024"],
                            ["What's the beta for UK retail companies as of March 15, 2024?"],
                            ["Calculate the unlevered beta for US pharmaceutical companies as of June 30, 2024"],
                            ["I need the beta for French energy companies as of December 31, 2024"],
                        ],
                        inputs=beta_msg,
                        label="Click an example to try it:"
                    )
                
                with gr.Column(scale=1):
                    beta_latest_md = gr.Markdown(WACC_STEP_DEFAULT_MARKDOWN["beta"])
                    gr.Markdown("""
                    ### 💡 Tips
                    
                    **Conversational Interface:**
                    - You can have a back-and-forth conversation with the agent
                    - If the agent asks for more information (like a valuation date), just respond in the chat
                    - The agent remembers the full conversation context
                    
                    **Example Flow:**
                    1. You: "I need the industry beta for European retail companies"
                    2. Agent: "What valuation date would you like to use?"
                    3. You: "December 31, 2024"
                    4. Agent: [Calculates and provides beta]
                    """)
            
            # Conversation state (internal Anthropic message format)
            beta_conversation_state = gr.State([])
            
            # Event handlers
            beta_submit_btn.click(
                fn=chat_with_agent,
                inputs=[
                    beta_msg,
                    beta_chatbot,
                    beta_conversation_state,
                    gr.State("Auto (let agent decide)"),
                    gr.State(False),
                    beta_context
                ],
                outputs=[beta_chatbot, beta_msg, beta_conversation_state]
            )
            
            beta_msg.submit(
                fn=chat_with_agent,
                inputs=[
                    beta_msg,
                    beta_chatbot,
                    beta_conversation_state,
                    gr.State("Auto (let agent decide)"),
                    gr.State(False),
                    beta_context
                ],
                outputs=[beta_chatbot, beta_msg, beta_conversation_state]
            )
            
            beta_clear_btn.click(
                fn=clear_conversation,
                inputs=None,
                outputs=[beta_chatbot, beta_conversation_state]
            )
        
        with gr.Tab("Equity Risk Premium (ERP)"):
            with gr.Row():
                with gr.Column(scale=2):
                    # Chat interface
                    erp_chatbot = gr.Chatbot(
                        label="Conversation",
                        height=500,
                        show_copy_button=True,
                        type="messages"
                    )
                    
                    erp_msg = gr.Textbox(
                        label="Your Message",
                        placeholder="e.g., What's the equity risk premium for Spain as of December 31, 2024?",
                        lines=2,
                        scale=4
                    )
                    
                    with gr.Row():
                        erp_submit_btn = gr.Button("Send", variant="primary", scale=1)
                        erp_clear_btn = gr.Button("Clear Conversation", variant="secondary", scale=1)
                    
                    # Optional inputs for size premium and company premium
                    with gr.Accordion("Optional: Size Premium & Company Premium", open=False):
                        erp_market_cap = gr.Number(
                            label="Market Capitalization (USD)",
                            value=None,
                            info="Optional: Market cap in USD (e.g., 50000000 for $50M). Used to calculate size premium from Kroll data. Applicable to any company. Note: Currently uses US Kroll data; currency conversion is a future enhancement.",
                            visible=True
                        )
                        erp_company_premium = gr.Number(
                            label="Company-Specific Premium (%)",
                            value=None,
                            info="Optional: Company-specific risk premium as percentage (e.g., 1.5 for 1.5%). Typically 0-5%. Represents idiosyncratic risk not captured by beta, ERP, or size premium.",
                            visible=True
                        )
                    
                    # Clickable examples for ERP
                    erp_examples = gr.Examples(
                        examples=[
                            ["What's the equity risk premium for Spain as of December 31, 2024?"],
                            ["I need the ERP for the United Kingdom for my WACC calculation as of March 15, 2024"],
                            ["What's the country risk premium for France as of December 31, 2024?"],
                            ["What's the ERP for the United States as of June 30, 2024?"],
                            ["I need the equity risk premium for Germany as of December 31, 2024"],
                            ["What's the ERP for Italy as of March 15, 2024?"],
                            ["I need the equity risk premium for UK as of December 31, 2024"],
                        ],
                        inputs=erp_msg,
                        label="Click an example to try it:"
                    )
                
                with gr.Column(scale=1):
                    erp_latest_md = gr.Markdown(WACC_STEP_DEFAULT_MARKDOWN["erp"])
                    gr.Markdown("""
                    ### 💡 Tips
                    
                    **Conversational Interface:**
                    - You can have a back-and-forth conversation with the agent
                    - If the agent asks for more information (like a valuation date), just respond in the chat
                    - The agent remembers the full conversation context
                    
                    **Cost of Equity Formula:**
                    - cost_of_equity = risk_free_rate + (beta × mature_market_erp) + additional_premiums
                    - Mature Market ERP: US ERP (multiplied by beta)
                    - Additional Premiums: Country CRP + Size Premium + Company Premium (added directly)
                    
                    **ERP Components:**
                    - Mature Market ERP: US ERP from Damodaran dataset (multiplied by beta)
                    - Country Risk Premium: Country-specific premium (added directly)
                    - Size Premium: Based on market cap from Kroll data (added directly, applicable to any company)
                    - Company Premium: User-provided idiosyncratic risk (added directly)
                    
                    **Size Premium:**
                    - Automatically calculated from Kroll data if market cap is provided
                    - Applicable to any company (market cap should be in USD)
                    - Currently uses US Kroll data for all geographies
                    - Note: Currency conversion is a future enhancement
                    - Based on market capitalization categories
                    
                    **Company-Specific Premium:**
                    - Optional user-provided premium for idiosyncratic risk
                    - Typically 0-5%
                    - Represents risks not captured by beta, ERP, or size premium
                    
                    **Example Flow:**
                    1. You: "I need the ERP for Spain"
                    2. Agent: "What valuation date would you like to use?"
                    3. You: "December 31, 2024"
                    4. Agent: [Calculates and provides ERP]
                    """)
            
            # Conversation state (internal Anthropic message format)
            erp_conversation_state = gr.State([])
            
            # Event handlers
            erp_submit_btn.click(
                fn=chat_with_agent,
                inputs=[
                    erp_msg,
                    erp_chatbot,
                    erp_conversation_state,
                    gr.State("Auto (let agent decide)"),
                    gr.State(False),
                    erp_context,
                    erp_market_cap,
                    erp_company_premium
                ],
                outputs=[erp_chatbot, erp_msg, erp_conversation_state]
            )
            
            erp_msg.submit(
                fn=chat_with_agent,
                inputs=[
                    erp_msg,
                    erp_chatbot,
                    erp_conversation_state,
                    gr.State("Auto (let agent decide)"),
                    gr.State(False),
                    erp_context,
                    erp_market_cap,
                    erp_company_premium
                ],
                outputs=[erp_chatbot, erp_msg, erp_conversation_state]
            )
            
            erp_clear_btn.click(
                fn=clear_conversation,
                inputs=None,
                outputs=[erp_chatbot, erp_conversation_state]
            )
        
        with gr.Tab("Cost of Debt"):
            with gr.Tabs():
                with gr.Tab("Corporate Debt"):
                    with gr.Row():
                        with gr.Column(scale=2):
                            debt_chatbot = gr.Chatbot(
                                label="Conversation",
                                height=500,
                                show_copy_button=True,
                                type="messages"
                            )
                            
                            debt_msg = gr.Textbox(
                                label="Your Message",
                                placeholder="e.g., What's the cost of debt for December 31, 2024?",
                                lines=2,
                                scale=4
                            )
                            
                            with gr.Row():
                                debt_submit_btn = gr.Button("Send", variant="primary", scale=1)
                                debt_clear_btn = gr.Button("Clear Conversation", variant="secondary", scale=1)
                            
                            with gr.Accordion("Optional: Tax Rate", open=False):
                                debt_tax_rate = gr.Number(
                                    label="Tax Rate (as decimal)",
                                    value=None,
                                    info="Optional: Tax rate as decimal (e.g., 0.21 for 21%, 0.25 for 25%). Used to calculate after-tax cost of debt. If not provided, the agent will prompt you for it.",
                                    visible=True
                                )
                            
                            with gr.Accordion("Optional: Debt Instrument Override & Helper", open=False):
                                debt_instrument_dropdown = gr.Dropdown(
                                    label="Corporate Yield Instrument",
                                    choices=DEBT_INSTRUMENT_CHOICES,
                                    value=INSTRUMENT_AUTO_LABEL,
                                    info="Select a specific FRED corporate yield series, or leave on Auto to let the agent assess credit quality and choose.",
                                )
                                gr.Markdown(DEBT_INSTRUMENT_HELP_MD)
                            
                            debt_examples = gr.Examples(
                                examples=[
                                    ["What's the cost of debt for December 31, 2024?"],
                                    ["I need the BAA corporate bond yield for March 15, 2024"],
                                    ["What's the corporate bond yield for my WACC calculation as of June 30, 2024?"],
                                    ["I need the cost of debt for a valuation as of December 31, 2024"],
                                    ["What's the BAA yield as of March 15, 2024?"],
                                ],
                                inputs=debt_msg,
                                label="Click an example to try it:"
                            )
                        
                        with gr.Column(scale=1):
                            debt_latest_md = gr.Markdown(WACC_STEP_DEFAULT_MARKDOWN["cost_of_debt"])
                            gr.Markdown("""
                            ### 💡 Tips
                            
                            **Conversational Interface:**
                            - You can have a back-and-forth conversation with the agent
                            - If the agent asks for more information (like a valuation date or tax rate), just respond in the chat
                            - The agent remembers the full conversation context
                            
                            **Cost of Debt:**
                            - Uses Moody's Seasoned BAA Corporate Bond Yield from FRED
                            - BAA bonds represent investment-grade bonds with moderate credit risk
                            - This is a simple proxy for cost of debt, commonly used for companies with BAA credit rating
                            
                            **Tax Rate:**
                            - Provide tax rate to calculate after-tax cost of debt
                            - Tax rate should be entered as a decimal (e.g., 0.21 for 21%, 0.25 for 25%)
                            - If not provided, the agent will prompt you for it
                            - After-tax cost of debt = Pre-tax cost of debt × (1 - Tax Rate)
                            
                            **Pre-Tax vs After-Tax:**
                            - Pre-tax cost of debt: The BAA yield from FRED (e.g., 5.74%)
                            - After-tax cost of debt: Used in WACC calculation (e.g., 5.74% × (1 - 0.21) = 4.53%)
                            - The agent will provide both if tax rate is provided
                            
                            **Use in WACC:**
                            - Cost of Debt is a key component of WACC
                            - WACC uses after-tax cost of debt to account for the tax shield
                            - After-tax cost of debt = Pre-tax cost of debt × (1 - Tax Rate)
                            
                            **Example Flow:**
                            1. You: "I need the cost of debt"
                            2. Agent: "What valuation date would you like to use?"
                            3. You: "December 31, 2024"
                            4. Agent: [Provides BAA yield and asks for tax rate]
                            5. You: "The tax rate is 21%"
                            6. Agent: [Provides pre-tax and after-tax cost of debt]
                            """)
                
                with gr.Tab("Lease Liabilities"):
                    with gr.Row():
                        with gr.Column(scale=2):
                            lease_chatbot = gr.Chatbot(
                                label="Conversation",
                                height=500,
                                show_copy_button=True,
                                type="messages"
                            )
                            
                            lease_msg = gr.Textbox(
                                label="Your Message",
                                placeholder="e.g., What's the incremental borrowing rate for leases as of December 31, 2024?",
                                lines=2,
                                scale=4
                            )
                            
                            with gr.Row():
                                lease_submit_btn = gr.Button("Send", variant="primary", scale=1)
                                lease_clear_btn = gr.Button("Clear Conversation", variant="secondary", scale=1)
                            
                            with gr.Accordion("Optional: Tax Rate", open=False):
                                lease_tax_rate = gr.Number(
                                    label="Tax Rate (as decimal)",
                                    value=None,
                                    info="Optional: Tax rate as decimal (e.g., 0.21 for 21%). Used to calculate the after-tax cost of leases.",
                                    visible=True
                                )
                            
                            with gr.Accordion("Optional: Lease Instrument Override & Helper", open=False):
                                lease_instrument_dropdown = gr.Dropdown(
                                    label="Lease Benchmark Instrument",
                                    choices=LEASE_INSTRUMENT_CHOICES,
                                    value=INSTRUMENT_AUTO_LABEL,
                                    info="Default uses the 5-year US Treasury. Override with a corporate series if you want a credit-adjusted lease proxy.",
                                )
                                gr.Markdown(LEASE_INSTRUMENT_HELP_MD)
                            
                            lease_examples = gr.Examples(
                                examples=[
                                    ["Estimate the lease incremental borrowing rate for my retail stores as of 2024-12-31"],
                                    ["What's a reasonable lease cost for a BBB company with 5-year leases on 2024-06-30?"],
                                    ["Use the 5-year Treasury to approximate my IFRS 16 lease rate for 2025-03-31"],
                                    ["We have AA credit; what lease cost should we use for 2024-09-30?"],
                                ],
                                inputs=lease_msg,
                                label="Click an example to try it:"
                            )
                        
                        with gr.Column(scale=1):
                            lease_latest_md = gr.Markdown(WACC_STEP_DEFAULT_MARKDOWN["lease_cost"])
                            gr.Markdown("""
                            ### 💡 Lease Tips
                            
                            - Lease liabilities behave like secured, medium-term debt.
                            - Auto mode assumes a BBB-level corporate lease rate (spread above the 5-year Treasury).
                            - Provide credit cues (rating, leverage, collateral) so the agent can tighten or widen the spread.
                            - Select the risk-free 5-year Treasury only if you plan to add your own spread manually.
                            - Enter tax rate to see after-tax lease cost (used in WACC just like debt).
                            """)
            
            debt_conversation_state = gr.State([])
            lease_conversation_state = gr.State([])
            
            debt_submit_btn.click(
                fn=chat_with_agent,
                inputs=[
                    debt_msg,
                    debt_chatbot,
                    debt_conversation_state,
                    gr.State("Auto (let agent decide)"),
                    gr.State(False),
                    debt_context,
                    gr.State(None),
                    gr.State(None),
                    debt_tax_rate,
                    debt_instrument_dropdown,
                ],
                outputs=[debt_chatbot, debt_msg, debt_conversation_state]
            )
            
            debt_msg.submit(
                fn=chat_with_agent,
                inputs=[
                    debt_msg,
                    debt_chatbot,
                    debt_conversation_state,
                    gr.State("Auto (let agent decide)"),
                    gr.State(False),
                    debt_context,
                    gr.State(None),
                    gr.State(None),
                    debt_tax_rate,
                    debt_instrument_dropdown,
                ],
                outputs=[debt_chatbot, debt_msg, debt_conversation_state]
            )
            
            debt_clear_btn.click(
                fn=clear_conversation,
                inputs=None,
                outputs=[debt_chatbot, debt_conversation_state]
            )
            
            lease_submit_btn.click(
                fn=chat_with_agent,
                inputs=[
                    lease_msg,
                    lease_chatbot,
                    lease_conversation_state,
                    gr.State("Auto (let agent decide)"),
                    gr.State(False),
                    lease_context,
                    gr.State(None),
                    gr.State(None),
                    lease_tax_rate,
                    lease_instrument_dropdown,
                ],
                outputs=[lease_chatbot, lease_msg, lease_conversation_state]
            )
            
            lease_msg.submit(
                fn=chat_with_agent,
                inputs=[
                    lease_msg,
                    lease_chatbot,
                    lease_conversation_state,
                    gr.State("Auto (let agent decide)"),
                    gr.State(False),
                    lease_context,
                    gr.State(None),
                    gr.State(None),
                    lease_tax_rate,
                    lease_instrument_dropdown,
                ],
                outputs=[lease_chatbot, lease_msg, lease_conversation_state]
            )
            
            lease_clear_btn.click(
                fn=clear_conversation,
                inputs=None,
                outputs=[lease_chatbot, lease_conversation_state]
            )
        with gr.Tab("Target Capital Structure"):
            with gr.Row():
                with gr.Column(scale=2):
                    capital_structure_chatbot = gr.Chatbot(
                        label="Conversation",
                        height=500,
                        show_copy_button=True,
                        type="messages"
                    )
                    
                    capital_structure_msg = gr.Textbox(
                        label="Your Message",
                        placeholder="e.g., What's a reasonable target capital structure for UK telecom operators as of 2024-12-31?",
                        lines=2,
                        scale=4
                    )
                    
                    with gr.Row():
                        capital_structure_submit_btn = gr.Button("Send", variant="primary", scale=1)
                        capital_structure_clear_btn = gr.Button("Clear Conversation", variant="secondary", scale=1)
                    
                    with gr.Accordion("Manual Overrides", open=False):
                        target_debt_ratio = gr.Number(
                            label="Target Debt / Total Capital (%)",
                            value=None,
                            info="Optional: Enter your own target debt percentage. The agent will cite it when summarizing.",
                            visible=True
                        )
                        lease_split_ratio = gr.Number(
                            label="Portion of Debt that is Lease Liabilities (%)",
                            value=None,
                            info="Optional: If you already know the split between corporate debt and leases, enter it here.",
                            visible=True
                        )
                        target_equity_ratio = gr.Number(
                            label="Target Equity / Total Capital (%)",
                            value=None,
                            info="Optional: Enter a target equity percentage if you want to enforce it. Otherwise the agent will compute 1 - debt.",
                            visible=True
                        )
                    
                    target_debt_ratio_state = gr.State(None)
                    lease_split_ratio_state = gr.State(None)
                    target_equity_ratio_state = gr.State(None)
                    
                    target_debt_ratio.change(
                        fn=normalize_override,
                        inputs=target_debt_ratio,
                        outputs=target_debt_ratio_state
                    )
                    lease_split_ratio.change(
                        fn=normalize_override,
                        inputs=lease_split_ratio,
                        outputs=lease_split_ratio_state
                    )
                    target_equity_ratio.change(
                        fn=normalize_override,
                        inputs=target_equity_ratio,
                        outputs=target_equity_ratio_state
                    )
                    
                    capital_structure_examples = gr.Examples(
                        examples=[
                            ["Based on European grocery retailers, what's a market-weighted capital structure?"],
                            ["Given the comps we used for beta, what debt and equity weights should we target?"],
                            ["Assume 40% debt with 25% of that as leases; confirm the resulting weights."],
                            ["If equity is 65% and leases are 10% of total capital, what's the implied debt split?"],
                        ],
                        inputs=capital_structure_msg,
                        label="Click an example to try it:"
                    )
                
                with gr.Column(scale=1):
                    capital_structure_latest_md = gr.Markdown(WACC_STEP_DEFAULT_MARKDOWN["capital_structure"])
                    gr.Markdown("""
                    ### 💡 Capital Structure Tips
                    
                    - Capital structure is used twice: to relever beta and to weight debt vs equity in WACC.
                    - Ideal flow: Use the latest beta comparable set to infer market leverage, then tailor it to the subject company.
                    - Capture the lease share of debt so we can apply separate costs for corporate debt vs leases.
                    - Provide manual overrides if you already have target weights; otherwise let the agent propose them and explain the rationale.
                    - Ensure the final debt + equity weights sum to 100%. Leases should be a subset of debt, not an extra bucket.
                    """)
            
            capital_structure_conversation_state = gr.State([])
            
            capital_structure_submit_btn.click(
                fn=chat_with_agent,
                inputs=[
                    capital_structure_msg,
                    capital_structure_chatbot,
                    capital_structure_conversation_state,
                    gr.State("Auto (let agent decide)"),
                    gr.State(False),
                    capital_structure_context,
                    gr.State(None),
                    gr.State(None),
                    gr.State(None),
                    gr.State(None),
                    target_debt_ratio_state,
                    lease_split_ratio_state,
                    target_equity_ratio_state,
                ],
                outputs=[capital_structure_chatbot, capital_structure_msg, capital_structure_conversation_state]
            )
            
            capital_structure_msg.submit(
                fn=chat_with_agent,
                inputs=[
                    capital_structure_msg,
                    capital_structure_chatbot,
                    capital_structure_conversation_state,
                    gr.State("Auto (let agent decide)"),
                    gr.State(False),
                    capital_structure_context,
                    gr.State(None),
                    gr.State(None),
                    gr.State(None),
                    gr.State(None),
                    target_debt_ratio_state,
                    lease_split_ratio_state,
                    target_equity_ratio_state,
                ],
                outputs=[capital_structure_chatbot, capital_structure_msg, capital_structure_conversation_state]
            )
            
            capital_structure_clear_btn.click(
                fn=clear_conversation,
                inputs=None,
                outputs=[capital_structure_chatbot, capital_structure_conversation_state]
            )

    wacc_assistant_send.click(
        fn=wacc_assistant_chat,
        inputs=[wacc_assistant_msg, wacc_assistant_chatbot, wacc_assistant_state, wacc_conversation_state],
        outputs=[
            wacc_assistant_chatbot,
            wacc_assistant_msg,
            wacc_assistant_state,
            wacc_conversation_state,
            wacc_progress_md,
            wacc_report_md,
            risk_free_latest_md,
            erp_latest_md,
            beta_latest_md,
            debt_latest_md,
            lease_latest_md,
            capital_structure_latest_md,
        ],
    )

    wacc_assistant_msg.submit(
        fn=wacc_assistant_chat,
        inputs=[wacc_assistant_msg, wacc_assistant_chatbot, wacc_assistant_state, wacc_conversation_state],
        outputs=[
            wacc_assistant_chatbot,
            wacc_assistant_msg,
            wacc_assistant_state,
            wacc_conversation_state,
            wacc_progress_md,
            wacc_report_md,
            risk_free_latest_md,
            erp_latest_md,
            beta_latest_md,
            debt_latest_md,
            lease_latest_md,
            capital_structure_latest_md,
        ],
    )

    wacc_assistant_reset.click(
        fn=reset_wacc_assistant,
        inputs=None,
        outputs=[
            wacc_assistant_chatbot,
            wacc_assistant_msg,
            wacc_assistant_state,
            wacc_conversation_state,
            wacc_progress_md,
            wacc_report_md,
            risk_free_latest_md,
            erp_latest_md,
            beta_latest_md,
            debt_latest_md,
            lease_latest_md,
            capital_structure_latest_md,
        ],
    )
    
    gr.Markdown("""
    ---
    
    **Data Sources:** 
    - Bank of England Statistical Interactive Database (IADB)
    - Federal Reserve Economic Data (FRED) for US Treasury yields and BAA corporate bond yields
    - IMF World Economic Outlook (WEO) for inflation differentials
    - Aswath Damodaran Country Risk Premium Dataset for ERP
    - Yahoo Finance (yfinance) for stock price and financial data
    
    **Powered by:** Claude Sonnet 4 (Anthropic)
    
    *This tool is for educational and research purposes. Always verify rates and betas for professional use.*
    """)


# Launch the app
if __name__ == "__main__":
    demo.launch(
        server_name="0.0.0.0",  # Allow access from network
        server_port=7860,
        share=False  # Set to True if you want a public URL
    )
