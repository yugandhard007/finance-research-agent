# Architecture

```mermaid
flowchart LR
    Q[Analyst question] --> P[Planner<br/>Claude structured output<br/>or rules fallback]
    P -->|ResearchPlan| G{Analyst gate<br/>--approve-plan}
    G --> E[Executor<br/>dependency waves,<br/>asyncio + retries + timeouts]
    subgraph Tools [Deterministic tools]
        F[SEC 10-K XBRL<br/>fiscal-period aware]
        PR[Prices]
        H[5-year history]
        V[DCF + reverse DCF<br/>peer multiples]
    end
    E --> F & PR & H
    F & PR & H --> V
    V --> VAL[Validator<br/>errors / warnings / gaps]
    VAL -->|peer data missing| R[Re-plan:<br/>swap peer]
    R --> E
    VAL --> S[Rules scorecard<br/>Positive / Neutral / Negative]
    S --> M[(SQLite memory<br/>what changed)]
    M --> W[Writer<br/>Claude or template]
    W --> GR[Grounding check<br/>every number traced]
    GR -->|ungrounded numbers| W
    GR --> OUT[Memo .md + report .json]
```

## Who decides what

| Decision | Made by | Why |
|---|---|---|
| Which companies and peers to research | LLM planner (rules fallback) | Language understanding; output is checked against the data universe |
| Task graph and execution order | Code | Always well-formed; independent fetches run in parallel |
| Every number (ratios, CAGR, DCF, multiples) | Code | Reproducible and testable |
| Is the data usable | Validator (code) | A checklist, not an opinion; no LLM can wave an error through |
| Positive / Neutral / Negative | Rules table (code) | The model never picks the verdict |
| Prose of the memo | LLM writer (template fallback) | Readability; then every number is traced back to the fact sheet |

## Data traps handled

1. **Filing year vs period year.** In SEC XBRL, a FY2026 10-K re-reports FY2024 and FY2025 with `fy=2026`. Grouping by `fy` silently returns the wrong year. Values are keyed by period end date and duration (350 to 380 days), keeping the latest filed figure so restatements win.
2. **Fiscal calendars.** Apple's year ends in September, NVIDIA's in late January, Microsoft's in June. Years are labelled by the calendar year the period ends in, and the validator warns whenever a comparison mixes calendars.
3. **Tags change between years.** Filers switch concepts (for example `NetIncomeLoss` to `ProfitLoss`, `PaymentsToAcquirePropertyPlantAndEquipment` to `PaymentsToAcquireProductiveAssets`, or stop tagging long-term debt). Each field has an ordered list of concepts; debt is reported as missing rather than as a partial sum.
4. **One odd year.** The DCF uses revenue × 3-year average FCF margin as its base, so a one-off payment or capex spike does not drive the valuation.

## Reliability

- Per-task timeout and retries with exponential backoff and jitter; missing data is not retried.
- A failed peer does not stop the run: valuation proceeds with the peers that loaded, then the orchestrator re-plans once with a replacement peer.
- LLM calls use structured outputs (Pydantic schemas) with server-side refusal fallback; any LLM failure falls back to the deterministic planner or writer, and the report records which one ran.
