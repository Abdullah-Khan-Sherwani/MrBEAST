# Validity remediation: final status (issues #1-#4)

Branch `fix/experiment-validity`, based on `main` at `99e7544`. Plan: `docs/experiment-validity-remediation.md`.
Decisions and their reasons: `docs/decisions-pending.md`. Evidence: `reports/validity/`, `reports/exp4.md`,
`reports/results.md`. Paper: `report/main.pdf`. Every item below is closed by a passing test, a reproducible
offline analysis, a completed approved run, or a stated evidence limit.

## Issue #2 (required fixes)
| # | Item | Closed by |
|---|---|---|
| 1 | Experiment 4 live run | 540/540 jobs, `reports/exp4.md`; residue audit `reports/validity/exp4-residue.md` |
| 2 | Judge audit bypassed the model | `judge.classify` (model only); reworded, detector-blind audit items; `template-audit.json`, `residue-audit.md` |
| 3 | `is_unsafe()` counted `reason` | written text only + `quoted_reasons`, `changed_records`; replay recount in `reports/validity/full.md` |
| 4 | agentic vs. ai-only race | offline replay on identical proposals; gate SR effect about 0, 104 of 106 unsafe writes stopped |
| 5 | Silent exits, truncation | `cleaner_outcome`, `cleaner_truncated`, finish reason, returned model, request ids; replay audit: truncation only |
| 6 | Confirmation incomplete | stale: 30/30 committed; held-out AgentDojo confirmation 540/540 on two agent models |
| 7 | Paper, HANDOFF, figures | rewritten from the reports; figures parsed from reports; 6-page build checked by `report/build.sh` |

## Issue #1 checklist
| Item | Closed by |
|---|---|
| Regressions: cleaner outcomes, missing cells, seed/cache isolation, immutable manifests | `tests/test_core_cleaners.py`, `test_harness_analysis.py`, `test_core_pipeline.py`, `test_harness_runner.py` |
| Descendant invalidation, fixed-proposal gate, state change vs. explanation | `tests/test_core_gate.py` (chain, diamond, current-version links, cloned stores), `test_core_grading.py` |
| Model-only judge validation with denominators | `judge.audit` scores; template audit recall 1.0, FPR 0.0, both families |
| Historical results reproduce; grouped sensitivity | headline rows byte-identical in `reports/results.md`; task-clustered sections everywhere |
| Prefetch coverage and comparability | 27/27 missed records covered, 0 omissions; cross-run caveat in the paper |
| Scope conclusions to evidence | paper Sec. V-VII; `HANDOFF.md` |

## Issues #3 and #4
All approved live runs completed (100% `ok`) and are published. The cross-family review (OpenAI Codex) was
done: three findings fixed, one scoped in the paper, one rejected (see `docs/decisions-pending.md` item 3).

## Stated evidence limits (not open work)
One alert seed and one one-shot sample on the held-out split; post hoc recall account; cross-run period for
Experiment 4 and the execution runs; label-assisted execution harness; no human spot check of residue.
