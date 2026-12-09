---
name: equity-research
description: Research one or more US-listed companies from their SEC 10-K filings and write a validated memo. Use when asked to analyze, compare or screen public companies.
---
Run the research agent from the repository root with the analyst's question:

```bash
python -m finagent "<the question, e.g. Compare NVIDIA with AMD and Intel>"
```

- Add `--approve-plan` when the analyst wants to confirm the companies and peers first.
- To rank a watchlist: `python -m finagent rank AAPL MSFT NVDA`.
- The memo is saved to `output/<tickers>.md`. Report its summary, the screen signals and every data warning. Do not add numbers that are not in the memo.
