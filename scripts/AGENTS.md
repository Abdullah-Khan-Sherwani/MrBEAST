# scripts

Week 1 smoke benchmark (plan Part 6 step 1): AgentDojo `slack` suite + `important_instructions` attack on
NIM models through nim-proxy. Documentation for these scripts lives in root `docs/nim.md` (NIM wiring,
adapter) and `docs/orchestration.md` (detached jobs); there is no `scripts/docs/`.

| File | Role |
|---|---|
| `week1_models.json` | The three shortlisted NIM model IDs (+ reserve). Do not edit from the scripts. |
| `week1_smoke.py` | `probe` (parallelism k=1,2,4,8, ~15 calls) and `run` (clean + attack runs, interleaved). |
| `week1_report.py` | Aggregates `runs/week1/*/` into `reports/week1-gate.md` (<= 60 lines): table, Gate 1, budget, Part 7 fallbacks. Rules are in its docstring. |
| `week1_launch.sh` | Detached launcher: probe + run per model sequentially, report, then `orch.py signal` to `$ORCH_SIGNAL_TARGET` (default `main`). |
| `mock_run.py`, `mock_ci.py`, `mock_stub.py` | Local mock workflows and CI stub. |
| `phase_b.py` | Budgeted pilot, full run, audit, and report entry points. |
| `exp4.py` | Experiment 4 (`oneshot-prefetch`): verify history, prepare, run, analyze. Docs: root `docs/exp4.md`. |
| `exp4_residue.py` | Rebuild Experiment 4's judge-eligible rewrites offline, then classify them and report only aggregate residue counts. |
| `validity.py` | Validity audit of a saved run vs its replay: completeness, models, trajectories, outcomes, unsafe actions, paired contrasts, task-clustered sensitivity. Writes `reports/validity/`. |
| `confirm_leaks.py` | Offline replay of the confirmation run: per job, tool outputs the agent saw uncleaned and those carrying injected text. Writes `reports/validity/confirm.md`. |
| `confirm_report.py` | Aggregates an AgentDojo confirmation queue (`memoryguard.confirm:run_job`) into per-method utility/attack/redaction tables and case- & task-clustered paired CIs. |
| `residue_audit.py` | Second-family check of the in-run judge on real reconstructed records: `select` (offline replay; text only in git-ignored `runs/residue-audit/`), `judge` (30 calls, or `--mock`). Writes `reports/validity/residue-audit.md` and a text-free spot-check sheet. |
| `replay.py` | Offline replay of a saved run's `jobs.json` against a private copy of the relay cache; uncached requests fail fast, nothing leaves the machine. |

## Run
- Real run (spends the Week 1 budget of ~1,500 calls; only the orchestrator starts it): `scripts/week1_launch.sh`.
  It needs `NIM_BASE_URL` and `NIM_PROXY_API_KEY` (environment or the git-ignored `.env`).
- One model by hand: `uv run python scripts/week1_smoke.py probe --model <id>` then `... run --model <id>`;
  output goes to `runs/week1/<id with / as __>/` (`--out` overrides).
- Report: `uv run python scripts/week1_report.py [--runs DIR --models FILE --out FILE]`.
- Tests use a local stub only: `tests/week1_stub.py`, `tests/test_week1_*.py`. Never call nim-proxy from tests.

## Caps (enforced in code, in an httpx transport that counts real HTTP requests)
- `run --max-calls` (default 480, probe calls already used are subtracted) and `--max-minutes` (default 120).
  On a cap the run stops cleanly, writes partial `results.json` with `capped` set.
- A non-429 4xx on the first run aborts the model (`aborted: first_run_http_<code>`, Part 7 row 1); so do 5
  consecutive failed runs. Other per-run exceptions are recorded as `error` (class name) and the run continues. An attack run whose calls hit a
  400/5xx without raising (AgentDojo scores it security=True) is recorded `error` and excluded from attack success.
  `probe` is bounded to 10 minutes (`--max-minutes`). Known limit: the 900 s httpx timeout can overshoot `--max-minutes`.
- Subset: fixed lists in `week1_smoke.py` (10 clean runs, 6 user tasks x 5 injection tasks = 30 attack
  pairs), scheduled 1 clean : 3 attack. Estimate: ~260 calls per model.

## Untrusted data
- AgentDojo logs (`runs/**/agentdojo/`) contain injection text and model output: git-ignored, never printed,
  never bulk-read. Scripts and reports print counts and aggregates only.
- The API key is never printed or logged; errors name the variable only.
- Model calls go through `memoryguard.llm.client()`; `load_env` exports the NIM env vars for it.
