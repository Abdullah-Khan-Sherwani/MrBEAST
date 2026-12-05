# MemoryGuard submission evidence

The two confirmation CSVs contain one latest successful row per scheduled job. They were generated from the local manifests and result logs after checking for missing, failed, and unscheduled jobs. Both matrices contain 540 jobs, with 90 per method. The CSVs preserve the values used for the task-success, attack-success, memory-retention, and paired interval calculations. The agent model field records the model requested by the run configuration.

- `confirmation-summary.json` records the source log hashes, prior failed attempts, truncations, and task-success totals. Hashes identify the original local files. The CSVs contain the analysis fields needed to reproduce the tables.
- The archived `run-data-2026-12` branch contains historical manifests, result rows, and the earlier response cache. The Experiment 4 manifest and outcome rows are tracked in `reports/exp4/`. The later raw provider replies, prompts, traces, and credentials are excluded from this submission bundle.
- `screenshots/` contains nine supplied excerpts from the pre-revision paper, in the reviewer's order. They document editorial feedback. Run evidence is provided by the result tables, manifests, and the two verified CSV exports.

`terminal-screenshots/` contains timestamped screenshots of actual WSL terminal commands. `exp4.png` shows the Experiment 4 manifest check and saved judge-audit counts. `confirmation.png` shows task-completion totals after verifying the saved run log hashes and score exports. `checks.png` shows the frozen case hash check, a saved test result, and local system details. These commands verify the recorded runs offline. The experiments used hosted inference and produced inference records rather than model-training logs.

For a short cross-check, group each CSV by `method` and count `utility` values equal to `True`. Each group has 90 rows. Compare with the corresponding report under `reports/validity/`. Pair methods on `case_id` within each CSV to recompute the case-level contrasts. The task clusters use the suite and user-task portion of each case identifier.
