"""
WACC Agent
LLM-powered assistant that orchestrates the full WACC builder pipeline.
"""

from __future__ import annotations

import json
import os
from dataclasses import asdict
from typing import Any, Dict, List, Optional

from anthropic import Anthropic
from dotenv import load_dotenv

from src.config.settings import ANTHROPIC_MAX_TOKENS, ANTHROPIC_MODEL
from src.services.wacc_builder import WACCInputs, WACCSummary, run_wacc_pipeline

load_dotenv()


def _summary_to_dict(summary: WACCSummary) -> Dict[str, Any]:
    """Convert WACCSummary dataclass to a JSON-serializable dict."""
    return asdict(summary)


class WACCAgent:
    """
    LLM-driven agent that guides the user through WACC construction.

    It asks follow-up questions to gather missing inputs, executes the Python
    WACC pipeline via a tool call, and returns detailed results with context.
    """

    def __init__(self) -> None:
        api_key = os.getenv("ANTHROPIC_API_KEY")
        if not api_key:
            raise ValueError("ANTHROPIC_API_KEY environment variable not set")

        self.client = Anthropic(api_key=api_key)
        self.latest_summary: Optional[WACCSummary] = None

        self.tools = [
            {
                "name": "run_wacc_pipeline",
                "description": (
                    "Executes the deterministic WACC builder pipeline once all required "
                    "inputs have been gathered. Returns the complete WACC summary "
                    "including each component (risk-free, ERP, beta, cost of debt, lease "
                    "cost, capital structure) plus the final WACC."
                ),
                "input_schema": {
                    "type": "object",
                    "properties": {
                        "valuation_date": {
                            "type": "string",
                            "description": "Valuation date in YYYY-MM-DD format.",
                        },
                        "geography": {
                            "type": "string",
                            "description": "Country/market for the cash flows (e.g., 'United Kingdom').",
                        },
                        "industry": {
                            "type": "string",
                            "description": "Industry description for selecting comparables.",
                        },
                        "ticker": {
                            "type": "string",
                            "description": "Optional ticker for context (e.g., 'BT.L').",
                        },
                        "tax_rate": {
                            "type": "number",
                            "description": "Corporate tax rate as decimal (0.21 for 21%).",
                        },
                        "lease_share": {
                            "type": "number",
                            "description": "Leases as % of total debt (decimal, default 0.15).",
                        },
                        "market_cap": {
                            "type": "number",
                            "description": "Market capitalization in USD (for ERP size premium).",
                        },
                        "company_premium": {
                            "type": "number",
                            "description": "Company-specific premium as decimal (0.02 = 2%).",
                        },
                        "target_debt_ratio": {
                            "type": "number",
                            "description": "Target debt / total capital ratio (decimal).",
                        },
                        "target_debt_to_equity": {
                            "type": "number",
                            "description": "Target debt-to-equity ratio (decimal).",
                        },
                        "debt_instrument_key": {
                            "type": "string",
                            "description": (
                                "FRED instrument key for cost of debt overrides "
                                "(e.g., 'ice_bbb', 'moody_baa')."
                            ),
                        },
                        "notes": {
                            "type": "string",
                            "description": "Optional free-form notes to include in the summary.",
                        },
                    },
                    "required": ["valuation_date", "geography", "industry"],
                },
            }
        ]

        self.tool_functions = {
            "run_wacc_pipeline": self._run_wacc_pipeline_tool,
        }

        self.system_prompt = """You are a senior valuation analyst helping build complete WACC studies.

Workflow expectations:
- Gather required inputs (valuation date, geography, industry) before running calculations.
- Ask clarifying questions if any critical detail is missing.
- Call the `run_wacc_pipeline` tool once inputs are ready.
- After each run, clearly explain every component, cite data sources, and highlight assumptions.
- When the user requests adjustments (new debt mix, revised tax rate, different instrument), rerun the pipeline with updated parameters and explain changes vs prior run.
- Encourage transparency: proactively mention how each component feeds the final WACC and surface any warnings returned by the tool.

Always operate conversationally, but ensure every reported number ties back to the structured tool output."""

    def _run_wacc_pipeline_tool(self, **payload: Any) -> Dict[str, Any]:
        """Adapter that executes the Python pipeline and stores the latest summary."""
        try:
            inputs = WACCInputs(
                valuation_date=payload["valuation_date"],
                geography=payload["geography"],
                industry=payload["industry"],
                ticker=payload.get("ticker"),
                tax_rate=payload.get("tax_rate"),
                lease_share=payload.get("lease_share"),
                market_cap=payload.get("market_cap"),
                company_premium=payload.get("company_premium"),
                target_debt_ratio=payload.get("target_debt_ratio"),
                target_debt_to_equity=payload.get("target_debt_to_equity"),
                debt_instrument_key=payload.get("debt_instrument_key"),
                notes=payload.get("notes"),
            )
        except KeyError as exc:
            return {"error": f"Missing required field: {exc}"}
        except Exception as exc:
            return {"error": f"Invalid WACC input payload: {exc}"}

        try:
            summary = run_wacc_pipeline(inputs)
        except Exception as exc:
            return {"error": f"WACC pipeline failed: {exc}"}

        self.latest_summary = summary
        return _summary_to_dict(summary)

    def chat(
        self,
        user_query: str,
        conversation_history: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        """
        Run a conversational turn with the WACC agent.

        Returns the assistant's answer, updated conversation history, and the most
        recent WACC summary (if the pipeline was executed during this turn).
        """

        if not user_query or not user_query.strip():
            return {"answer": "", "messages": conversation_history or [], "summary": self.latest_summary}

        messages: List[Dict[str, Any]] = list(conversation_history or [])
        messages.append({"role": "user", "content": user_query})
        self.latest_summary = None

        while True:
            response = self.client.messages.create(
                model=ANTHROPIC_MODEL,
                max_tokens=ANTHROPIC_MAX_TOKENS,
                system=self.system_prompt,
                tools=self.tools,
                messages=messages,
            )

            if response.stop_reason == "tool_use":
                tool_results = []
                for block in response.content:
                    if block.type != "tool_use":
                        continue

                    tool_name = block.name
                    tool_input = block.input or {}
                    tool_fn = self.tool_functions.get(tool_name)
                    if not tool_fn:
                        result_payload = {"error": f"Unsupported tool requested: {tool_name}"}
                    else:
                        try:
                            result_payload = tool_fn(**tool_input)
                        except Exception as exc:  # pragma: no cover - defensive
                            result_payload = {"error": f"Tool execution failed: {exc}"}

                    tool_results.append(
                        {
                            "type": "tool_result",
                            "tool_use_id": block.id,
                            "content": json.dumps(result_payload),
                        }
                    )

                messages.append({"role": "assistant", "content": response.content})
                messages.append({"role": "user", "content": tool_results})
                continue

            final_text = next(
                (block.text for block in response.content if hasattr(block, "text") and block.text),
                "",
            )
            messages.append({"role": "assistant", "content": response.content})

            return {
                "answer": final_text,
                "messages": messages,
                "summary": self.latest_summary,
            }

