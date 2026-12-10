| Eval | Result | Gate |
|---|---|---|
| 10-K figure extraction vs reported values | 100% (20 figures) | 100% |
| Planner picks the right companies (rules) | 100% (20 questions) | ≥90% |
| Planner peer policy (rules) | 100% | ≥90% |
| Planner picks the right companies (LLM) | 90% | report only |
| Validator catches injected faults | 100% (108 injected faults across 18 companies) | ≥95% |
| Validator errors on clean data | 0% | 0% |
| Grounding check catches fabricated numbers | 100% (100) | ≥95% |
| Grounding check flags real numbers | 0% (100) | ≤2% |
| End-to-end runs with a valid report | 100% (20 questions) | ≥95% |
| Memo numbers traced to facts (mean / min) | 98% / 75% | report only |
| Latency per question (p50 / max) | 41.391s / 53.48s | report only |

**Release gate: PASS**
