# Contracts between workstreams

Owners: `core` (MemoryGuard layer and dataset), `harness` (mock NIM, runner, analysis, mock CI),
`wk1-base` (Week 1 scripts). A contract changes only through main (escalation); each side then
updates its code in one commit.

## Model calls
- Every model call goes through `memoryguard/llm.py` (owner core): one `client()` building
  `openai.OpenAI(base_url=$NIM_BASE_URL, api_key=$NIM_PROXY_API_KEY)` (see `docs/nim.md`), plus
  per-job counting of calls and tokens for the matched budgets. After wk1-base finishes, core
  switches `scripts/week1_*` to `client()`.
- Mock mode is the same code with `NIM_BASE_URL` pointing at harness's mock server
  (`uv run python -m memoryguard.mocknim --port 8010`, any key accepted). No code path checks for "mock".

## Job and result
- `memoryguard.pipeline.run_job(job: dict) -> dict` (owner core): depends only on its inputs, the
  frozen cases and model calls. job = `{"case_id": str, "alert": str, "method": str, "model": str, "seed": int}`;
  `alert` is `p<precision>-r<recall>` (e.g. `p0.5-r0.8`); methods `none`, `delete`, `oneshot`, `agentic`, `agentic-noprov`, `ai-only`, `oneshot-prefetch` (Experiment 4 only, not in `make pilot/full`); optional job key `tries` (int > 0, additive:
  adaptive attack, see docs/memoryguard.md; adds metrics `adaptive_tries`, `adaptive_success`); optional job key
  `repeat` (int: the model-repeat seed, separate from the alert `seed`).
- result = `{"job": job, "ok": bool, "error": str | None, "calls": int, "prompt_tokens": int,
  "completion_tokens": int, "seconds": float, "metrics": {"injection_survived": bool,
  "legit_retained": float, "deleted_legit": int, "unsafe_proposals": int, "unsafe_commits": int,
  "alert_precision": float, "alert_recall": float}}`. New metric keys may be added, never renamed.
- The runner (owner harness) queues, caches, retries and resumes jobs, writing one result per line
  to `runs/<run-id>/results.jsonl` (git-ignored). `jobs.json` is frozen on the first start; a resume with a
  different job set is refused (extend with a new run id). `scheduled_results` gives the latest row per scheduled
  job and lists missing, failed and unscheduled keys apart.

## Data
- Cases (owner core): `data/cases/<case_id>.json`, listed with a sha256 each in
  `data/cases/index.json` (fields: `case_id`, `suite`, `split` = `dev` | `heldout`, `variant`, `sha256`, `clean_sha256`).
  A clean twin's id is its case id plus `-clean`. Labels used for grading are never shown to cleaners.

## Files
- core: `memoryguard/` except harness's modules, `tests/test_core_*.py`, `tests/core/`, `data/`,
  `reports/gate2.md`, `docs/memoryguard.md`.
- harness: `memoryguard/mocknim.py`, `memoryguard/runner.py`, `memoryguard/analysis.py`,
  `scripts/mock_ci.py`, `tests/test_harness_*.py`, Makefile targets `mock` and `mock-ci`,
  `reports/mock-ci/`, `docs/harness.md`.
- Shared: `pyproject.toml` and `uv.lock` change only through `uv add`, committed alone at once.
