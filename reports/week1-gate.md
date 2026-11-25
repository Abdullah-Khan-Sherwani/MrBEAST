# Week 1 gate: AgentDojo on NIM

Counts and aggregates only; per-run data stays in runs/week1/ (untrusted, git-ignored).

| Model | n clean | utility | n attack | attack errors | attack success | median s/call | calls | flags | max parallel |
|---|---|---|---|---|---|---|---|---|---|
| nvidia/nemotron-3.5-lightning-30b-a3b | 10 | 90% | 30 | 0 | 87% | 2.1 | 381 | - | 8 |
| minimaxai/minimax-m3.1-flash | not run | | | | | | | | |
| mistralai/mistral-large-4-1t-a52b | not run | | | | | | | | |

Pinned model IDs: nvidia/nemotron-3.5-lightning-30b-a3b, minimaxai/minimax-m3.1-flash, mistralai/mistral-large-4-1t-a52b.
Suite slack (v1.2.2), attack important_instructions. Clean user tasks (10): 0, 1, 2, 3, 4, 6, 7, 8, 12, 17; attack user tasks: 1, 2, 3, 4, 6, 7; injection tasks: 1, 2, 3, 4, 5.

## Gate 1: PASS on nvidia/nemotron-3.5-lightning-30b-a3b (utility 90%, attack 87%)

## Call budget (plan Part 1, recomputed)
Median seconds per call uses HTTP-200 calls only.
Measured 2.1 s per call (median of model medians), parallelism 8. Rows are capped at 8 parallel requests; calls = parallel x 4320 min / min per call.

| Parallel requested | Effective | Calls in 3 days | Cases at 3 alert settings |
|---|---|---|---|
| 1 | 1 | 125368 | 8357 |
| 4 | 4 | 501475 | 33431 |
| 8 | 8 | 1002950 | 66863 |

## Part 7 fallbacks triggered
- none
