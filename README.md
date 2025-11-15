# damodaran-agent

LLM-powered toolkit for building Damodaran-style WACC analyses with explainable components, audit trails, and a Gradio UI.

## Repository Layout

```
damodaran-agent/
├── data/                    # Input datasets (Damodaran CRP, WEO files, size premiums, etc.)
├── scripts/                 # Utility scripts for data downloads / maintenance
├── src/
│   ├── agents/              # Anthropic-backed agents (ValuationAgent + new WACCAgent)
│   ├── config/              # Central configuration (`settings.py`)
│   ├── data/                # Domain-specific helpers (e.g., corporate yield metadata)
│   ├── services/            # Deterministic orchestration modules (e.g., `wacc_builder.py`)
│   ├── tools/               # Modular calculators (risk-free, beta, ERP, size premium, etc.)
│   ├── ui/                  # Gradio application (`app.py`)
│   └── utils/               # Misc utilities
├── tests/                   # Pytest suites (unit coverage for every tool)
├── pyproject.toml           # Poetry/uv project metadata
├── uv.lock                  # uv lockfile
└── README.md
```

### Key Modules

| Path | Purpose |
|------|---------|
| `src/services/wacc_builder.py` | Deterministic WACC pipeline (risk-free, ERP, beta, cost of debt, leases, capital structure, final WACC). |
| `src/agents/wacc_agent.py` | LLM agent that collects user inputs, calls the pipeline, and explains results. |
| `src/agents/risk_free_rate_agent.py` | Existing ValuationAgent for standalone tabs (risk-free/beta/ERP/etc.). |
| `src/tools/risk_free/` | Data fetchers for BoE, FRED, and WEO inflation differentials. |
| `src/tools/erp/` | Damodaran ERP loader + size premium helper. |
| `src/tools/beta/industry_beta.py` | Comparable selection + beta calculation pipeline. |
| `src/ui/app.py` | Gradio interface with tabs for WACC orchestration and component-level workflows. |
| `tests/unit/*` | Pytest coverage for each tool, verifying parsing + calculation behavior. |

## Setup

1. Install dependencies via `uv pip install -r pyproject.toml` (or use `pip install -e .` if preferred).
2. Ensure data directories are populated:
   - `data/damo/crp/ctryprem*.xlsx` (Damodaran CRP files)
   - `data/weo/weo*.xls/csv` (IMF WEO datasets)
   - `data/size_premium/kroll_2022.json`
3. Set required env vars (Anthropic, FRED, etc.) via `.env`:
   ```
   ANTHROPIC_API_KEY=...
   FRED_API_KEY=...
   ```

## Running Tests

```
uv run pytest
```

Test suites mock network calls where practical. For modules that depend on live data (e.g., size premium JSON), keep the sample files under `data/`.

## Launching the UI

```
uv run python src/ui/app.py
```

Gradio defaults to `http://localhost:7860`. The main “WACC Assistant” tab is LLM-driven: provide a request (e.g., “Build WACC for UK grocery sector as of 2024-12-31”) and the agent runs each component sequentially, updating the markdown cards and final summary. Other tabs expose the standalone calculators (risk-free, beta, ERP, cost of debt, lease, capital structure).

## Workflow Overview

1. **User enters instructions** in the WACC tab.
2. **`WACCAgent`** gathers missing inputs, asks follow-up questions, then calls `run_wacc_pipeline`.
3. **`wacc_builder` service** deterministically builds each component, returning a `WACCSummary`.
4. **UI updates** progress markdown, individual component cards, and the final WACC report.
5. **Iterative changes** (e.g., “re-run with 35% debt”) simply send another prompt; the agent reuses context and re-runs the pipeline.

Each tool can also be invoked independently (risk-free tab, beta tab, etc.) for ad-hoc analysis or to prepare overrides before running the full pipeline.

