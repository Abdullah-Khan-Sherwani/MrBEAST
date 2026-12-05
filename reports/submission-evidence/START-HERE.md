# MemoryGuard submission evidence

Start with the PDF at `report/main.pdf`. The submission PDF has the verified NeurIPS proceedings citation for reference [5]. The paper body and experiment results match the approved report.

## Source and data

- [Source code and commit history](https://github.com/Abdullah-Khan-Sherwani/MrBEAST/tree/869470f6ee2fd4cad7d827a00263c947d3ca8132)
- [Frozen cases and clean twins](https://github.com/Abdullah-Khan-Sherwani/MrBEAST/tree/869470f6ee2fd4cad7d827a00263c947d3ca8132/data/cases)
- [Historical run manifests and results](https://github.com/Abdullah-Khan-Sherwani/MrBEAST/tree/5b4ecc42c79984d253a11567c946d775e91b20ee/results)

The dataset contains 150 AgentDojo task/injection pairs and 150 clean twins. Preprocessing converted tool outputs into source-tagged memory records, normalized nondeterministic fields, preserved record IDs in each twin, and stored grading labels separately from cleaner inputs. The case index includes the SHA-256 values for both files in each pair. All 300 file hashes were checked against the approved GitHub tree. See `data/AGENTS.md` for the dataset layout.

## Run evidence

- `reports/submission-evidence/terminal-screenshots/` has four terminal captures showing the test run, Experiment 4 configuration and results, and downstream confirmation.
- `reports/submission-evidence/fresh-make-check.log` is the saved transcript for the 340 passing tests. See `fresh-validation.txt` in the same directory for its timestamp, tested commit, and hash. The paper and evidence changed after that test commit. The test and experiment code did not.
- `reports/submission-evidence/job-evidence.jsonl.gz` contains the scheduled jobs and recorded attempts behind the seven major run matrices. The export retains numeric outcomes, timings, token counts and failure status. It excludes free-text provider errors, prompts, replies and credentials. Open it with a gzip reader. Each JSON line gives a run name and distinguishes the schedule from an attempt. Use the last attempt for each complete job key to reproduce the headline results.
- `reports/submission-evidence/evidence-reconciliation.json` records the source hashes, coverage, failed attempts, truncations and checked headline values. The two confirmation CSVs and reports under `reports/validity/` contain the downstream results and comparisons. `reports/exp4/` holds the configured worker count, model, budgets, alerts and the prefetch outcomes. The result plots are in `report/figures/`.
- `reports/submission-evidence/original-40-case-pilot.md` is the contemporaneous summary from [commit e25df0f](https://github.com/Abdullah-Khan-Sherwani/MrBEAST/blob/e25df0f43aebba49586d07df025e463282cfa614/reports/results.md). The matching per-job records are in the expanded pilot4 run. See `pilot40-reconciliation.json` for the original sampler, all 40 selected IDs, and the verification. The 720 jobs reproduce all three pilot estimates and the exact cleaner call and token totals.

## Reproducibility

The environment was Python 3.12 and AgentDojo 0.1.35. `pyproject.toml` and `uv.lock` record the environment and exact dependencies. The paper records pilot alert seeds 0, 1 and 2 and held-out seed 0. AgentDojo supplied the simulated tasks. The terminal configuration screenshot shows the Experiment 4 settings, and the result screenshots, exports and reports show the measured outcomes. Local verification ran in WSL on an AMD Ryzen 5 240 host. NVIDIA NIM provided hosted inference. The provider's hardware and per-response model revisions were not recorded. No model training was performed.

