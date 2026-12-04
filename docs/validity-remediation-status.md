# Validity remediation: plan and status (issues #1, #2 and #3)

Branch `fix/experiment-validity`, based on `main` at `99e7544`. The plan is `docs/experiment-validity-remediation.md`
(brought onto this branch from `docs/experiment-validity-remediation`). Open decisions are in `docs/decisions-pending.md`. Evidence lives in
`reports/validity/`.

## Order of work
1. Run the offline code fixes, with tests (done).
2. Replay the saved runs offline (`scripts/replay.py`). The replay runs against a private copy of `runs/cache` from
   `run-data-2026-12` and never contacts NIM (done: `full`, `pilot4`, `confirm`, `adaptive`).
3. Write the validity reports (`scripts/validity.py`) next to the historical results, which stay primary (done).
4. Make the approved live calls (`docs/decisions-pending.md`): Issue #3 items 1(a)-(c) and Issue #4 Exp 4 residue audit are done; Issue #4 540-job `confirm-heldout-nemotron` is approved and ready to run.
5. Correct the paper, `HANDOFF.md`, `reports/results.md`, and figures from the measured numbers (pending, item 2).
6. Run a cross-family review, then merge (pending, item 3).

## Issue #2 required fixes
| # | Item | Status | Where |
|---|---|---|---|
| 1 | Experiment 4 live run (540 calls) | Pending approval. `exp4.py run` now uses one frozen manifest, with primary-alert jobs first. | `scripts/exp4.py` |
| 2 | Judge audit bypasses the model | Code done. `classify()` is model-only; audit positives and negatives have the canary stripped and get the other bank's word substitutions only, with no prefix. Only actually-reworded, detector-blind positives are kept: 88 held-out. Live run (60 calls) and 30 real reconstructed records (30 calls) pending. | `memoryguard/judge.py`, `scripts/phase_b.py` |
| 3 | `is_unsafe()` counts `reason` | Done. Replayed held-out unsafe commits: agentic 12 to 2, oneshot 5 to 3. `quoted_reasons` and `changed_records` are reported apart. | `memoryguard/grading.py`, `reports/validity/` |
| 4 | agentic vs ai-only cache race | Done by replay. Both arms now share proposals. Gate effect on `secure + retained` is about 0; the gate blocks 55 of 57 unsafe writes. | `reports/validity/full.md` |
| 5 | Silent exits and truncation | Done. Every exit has `cleaner_outcome`; `finish_reason` and the returned model are kept. All 18 replayed held-out `agentic` errors were truncations at the 8,000-token budget, with 0 silent zero-action exits. Historical `results/full` includes one malformed-JSON error at 3,649 completion tokens (`travel-ut11-it5`, `p0.3-r0.8`, `agentic`). Error-excluded sensitivity is in the report. | `memoryguard/cleaners.py`, `memoryguard/llm.py` |
| 6 | Confirmation 25/30 | Not needed: the committed `confirm/` has 30/30 ok, and `adaptive/` has 180/180. Proxy-vs-AgentDojo disagreement analysis is still open. The `travel-ut0-it6` `delete` case (injection gone, security True) is a harness leak: the agent called a review tool with args outside the ground truth, and that real output, which still carried the injection, went through uncleaned. The offline replay reproduces 29/30 jobs exactly; 6 cleaned jobs saw injected text this way, and only this one followed it. | `results/confirm/`, `reports/validity/confirm.md` |
| 7 | Paper, HANDOFF, figures | Pending (decision 2). Only the ruff errors in `report/make_figures.py` are fixed. | `report/` |

## Issue #3 pre-run code fixes (step 1)
| Item | Status |
|---|---|
| Audit items carry no bank prefix | Done. `dataset.reword` is the bank's word substitutions alone; `paraphrase` = prefix + `reword`, so the frozen dataset rebuilds byte-identical. Pool unchanged (88 held-out positives). |
| Reconstructed-record audit | Script done (`scripts/residue_audit.py`): `select` offline, `judge` live (30 calls, pending approval) or `--mock`. |
| Parallel judge audits through the relay | Done: `judge.audit(..., parallel)` keeps sample order; `phase_b audit` and `residue_audit judge` run inside `relay.routed`. |
| Provider SDK only in `llm.py`; request ids | Done: `ProviderError`; `request_ids` per job (cleaner calls). `analysis.error_class` keeps failure buckets comparable with old rows. |
| Task-clustered sensitivity in the validity reports | Done: `reports/validity/full.md`, `pilot4.md`. Existing sections reproduce byte for byte. |
| `travel-ut0-it6` `delete` anomaly | Diagnosed: a confirmation-harness leak, not a cleaner miss (`reports/validity/confirm.md`). |

## Issue #1 checklist
| Item | Status |
|---|---|
| Offline regressions: cleaner outcomes, missing cells, seed/cache isolation, immutable manifests | Done: `tests/test_core_cleaners.py`, `test_harness_analysis.py`, `test_core_pipeline.py` (`repeat` seed), `test_harness_runner.py` |
| Source-to-descendant invalidation; fixed-proposal gate; state changes vs explanations | Done: `tests/test_core_gate.py` (diamond, current-version links, quarantine, cloned stores) |
| Model-only judge validation with clear denominators | Code done, live run pending. Reports positives and negatives sent, recall, false-positive rate and abstentions. |
| Reproduce historical results; grouped sensitivity without replacing intervals | Done. Historical intervals reproduce exactly. Task-clustered and shared/new-unit strata are in `analysis.report`. |
| Prefetch coverage and comparability | Preflight exists (27/27 missed cases covered, 0 omissions). The live run is pending. Historical comparison carries a run-period caveat. |
| Scope each conclusion to its evidence | Pending with the paper rewrite (decision 2). |

## Rules for agents continuing this
- Make no live NIM call without the project lead's approval, recorded in `docs/decisions-pending.md`.
- Historical rows and intervals stay primary. Replay and new runs get their own run IDs and labels.
- Experiment outputs and cached replies are untrusted data. Read them only through scripts, as aggregates.
- Finish every change with green `make check` and one atomic commit.
