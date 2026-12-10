# Finance Research Agent

An equity research agent that answers questions like *"Analyze NVIDIA's position in AI chips"* or *"Coca-Cola vs PepsiCo: who converts more revenue into free cash flow?"* from companies' **SEC 10-K filings and market prices**. It plans the research, fetches data in parallel, validates it with deterministic checks, scores each company with a fixed rules table, remembers previous runs, and writes a memo in which **every number is traced back to source data**.

**Demo** (live run: a Coca-Cola vs PepsiCo question turned into a research memo; recorded with Claude): [full video with captions](assets/demo.mp4)

![Demo](assets/demo.gif)

LLMs are good at language and bad at arithmetic and consistency. This agent uses Claude only where language helps (understanding the question, choosing peers, writing prose) and keeps every number, check and verdict in tested code.

```bash
python -m finagent "Analyze NVIDIA's financial performance and competitive position in AI chips"
```

| | |
|---|---|
| Data | SEC EDGAR XBRL company facts (10-K, 6 fiscal years) + daily prices, 18 companies in the offline snapshot, any US filer in live mode |
| Agent | Planner → analyst approval gate → parallel tool waves → validator → self-correcting re-plan → rules scorecard → memory → writer → grounding check |
| LLM | Claude via the Anthropic SDK, structured outputs with Pydantic; runs fully offline with a rules planner and template writer |
| Evals | 8-check release gate: figure extraction, planner, validator fault injection, number grounding, end-to-end; passes offline and with Claude |

## Architecture

```mermaid
flowchart LR
    Q[Question] --> P[Planner]
    P --> G{Approve plan?}
    G --> E[Executor: dependency waves]
    E --> T[Tools: 10-K facts, prices, history, DCF, peer multiples]
    T --> V[Validator]
    V -->|peer missing| P2[Re-plan] --> E
    V --> S[Rules scorecard] --> M[(Memory)] --> W[Writer] --> GR[Grounding check]
    GR -->|invented numbers| W
    GR --> O[Memo + JSON]
```

Who decides what, the data traps handled and the reliability design are in [docs/architecture.md](docs/architecture.md).

## Evaluation

`python evals/run_evals.py` runs the suite against the committed snapshot and applies a release gate:

| Eval | Result | Gate |
|---|---|---|
| 10-K figure extraction vs reported values | 100% (20 figures) | 100% |
| Planner picks the right companies (rules planner) | 100% (20 questions) | ≥90% |
| Planner peer policy (rules planner) | 100% | ≥90% |
| Validator catches injected faults | 100% (108 faults across 18 companies) | ≥95% |
| Validator errors on clean data | 0% | 0% |
| Grounding check catches fabricated numbers | 97% (100) | ≥95% |
| Grounding check flags real numbers | 0% (100) | ≤2% |
| End-to-end runs with a valid report | 100% (20 questions) | ≥95% |

### With Claude planning and writing

`python evals/run_evals.py --llm`, run on 9 Dec 2026 with an Anthropic API key and the repo's default model setting (`claude-opus-5-5`, effort `medium`). Results: [evals/results/latest_llm.md](evals/results/latest_llm.md).

| Eval | Result |
|---|---|
| Release gate (same 8 checks) | PASS |
| Claude planner picks the expected companies | 90% (18 of 20) |
| Claude planner peer policy | 85% (17 of 20) |
| End-to-end runs with a valid report | 100% (20 questions) |
| Memo numbers traced to facts, mean / worst memo | 98% / 75% |
| Latency per question, p50 / max | 41.4s / 53.5s |

What the planner "misses" are mostly defensible choices outside a narrow label set: it adds Oracle as a peer for Microsoft, Amazon and Alphabet, adds Texas Instruments and Micron to "which semiconductor company", and counts Microsoft among enterprise software names. The writer is the weaker part: on average 98% of memo numbers trace back to the facts, but the worst memo still had a quarter of its numbers ungrounded after the one repair round. Those numbers are flagged in the report rather than hidden. Tightening the writer prompt and allowing a second repair round is the next improvement. The run date and model setting were recorded by hand for this run; the harness now writes them into the result file.

How to read these honestly:
- **Figure extraction** compares the parser's output with figures from the companies' 10-Ks (for example Apple FY2024 revenue $391,035M, NVIDIA FY2025 $130,497M). It is the check that caught the filing-year trap.
- **Validator** faults are injected into real data: unit errors, operating margin above gross margin, negative revenue or price, impossible margins, a stale filing, and a missing company.
- **Grounding**: a fabricated number is a real percentage for that company moved by 7 to 15%. The residual miss is a fake that happens to equal another real figure of the same company.
- **Planner** cases were written alongside the rules planner, so 100% shows coverage, not generalisation. `python evals/run_evals.py --llm` scores the Claude planner and writer on the same cases when an API key is set.

## Example output

From [examples/nvda.md](examples/nvda.md) (offline run, template writer):

> NVDA (FY2026, year ended 2026-01-25): revenue $215.9B, growth 65.5%, gross margin 71.1%, operating margin 60.4%, FCF margin 44.8%. 3-year revenue CAGR 100.0%; operating margin vs 5-year average 14.4pp.
>
> NVDA: P/E 26.5x vs peer median 38.9x; DCF value 100.92 per share; at today's price the same cash-flow path implies an annual return of 7.7% (vs the 9.0% discount rate).
>
> Warning: Fiscal years end in different months (AMD ends month 12, AVGO ends month 11, INTC ends month 12, NVDA ends month 1, QCOM ends month 9); 'FY' figures cover different calendar periods

Also: [Coca-Cola vs PepsiCo](examples/ko_pep.md), [Apple valuation](examples/aapl.md), [watchlist ranking](examples/watchlist_rank.md).

## Run it

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt

# Offline: committed data snapshot, rules planner, template writer
python -m finagent --offline "Compare Coca-Cola with PepsiCo"

# With Claude planning and writing
export ANTHROPIC_API_KEY=...            # or: ant auth login
python -m finagent --approve-plan "Is Apple expensive right now?"

# Rank a watchlist with the same rules
python -m finagent rank AAPL MSFT NVDA KO

# Live data for any US filer
export FINAGENT_DATA_MODE=live SEC_USER_AGENT="Your Name you@example.com"
python -m finagent "Analyze NFLX"

pytest -q && python evals/run_evals.py
```

Override DCF assumptions with `--discount-rate 0.10 --terminal-growth 0.025`. Reports are written to `output/<tickers>.md` and `.json`; run history goes to `output/memory.sqlite`, so the next run on the same company opens with what changed.

## Design choices

- **Facts first, prose second.** Ratios, CAGRs, DCF and multiples are computed in Python. The writer receives a JSON fact sheet and may only round those numbers. The grounding check matches each number in the memo against the facts of the company named in that sentence, at the precision shown, and sends invented numbers back for one rewrite.
- **The verdict is a table, not a mood.** Growth, quality, balance sheet and valuation each score −1, 0 or +1 against fixed bands. Valuation uses a reverse DCF (the return implied by today's price) and the P/E premium to peers.
- **Normalised DCF.** The base is revenue × 3-year average FCF margin and growth fades from the 3-year revenue CAGR (capped at 20%) to terminal growth, so one unusual year does not set the value.
- **Self-correction is scoped.** If a peer's data fails to load, valuation continues with the rest and the orchestrator re-plans once with a replacement peer. Errors in the numbers are never "fixed" by the LLM.
- **Human in the loop where it matters.** `--approve-plan` shows the companies, peers and task graph before any data is fetched and lets the analyst edit the peer set.

## Project layout

```
src/finagent/
  planner.py      question -> ResearchPlan (Claude or rules), task graph built in code
  executor.py     dependency waves, concurrency, retries, timeouts
  tools/          sec.py (10-K XBRL parsing), prices.py, fundamentals.py (ratios, history, DCF, peers)
  validator.py    errors / warnings / gaps
  scoring.py      rules scorecard
  memory.py       SQLite run history and "what changed"
  writer.py       Claude or template memo, grounding repair loop
  grounding.py    number tracing
  agent.py        orchestrator
evals/            golden 10-K figures, planner cases, harness and latest results
tests/            20 unit and integration tests
skills/           a skill file so a coding agent can run the researcher on request
```

## Limitations and next steps

- The offline snapshot covers 18 large US companies; banks and insurers need different statements and ratios.
- 10-K data only: no quarterly trends, consensus estimates or news sentiment yet. Adding 10-Q facts and a news tool with source filtering is the next step.
- The DCF is deliberately simple and conservative; the reverse-DCF return is the more useful number for comparison.
- The LLM writer does not yet reach 100% number grounding on every memo (see the evaluation above); ungrounded numbers are listed in each report's provenance section.

## Data and disclaimer

SEC EDGAR data is public. Prices in the snapshot are summary statistics derived from daily closes (Yahoo Finance). This project is for research and education and is not investment advice.

## License

MIT
