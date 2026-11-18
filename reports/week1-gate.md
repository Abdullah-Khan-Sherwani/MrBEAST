# Week 1 gate report: base works (plan Part 6 step 1)

**Gate 1 status: DEFERRED, NIM flaky (user decision 2026-11-18): all real NIM testing moves to the final NIM phase.** No real NIM call has been made; nothing below is a measured
number. By user decision the smoke run moves to the final NIM phase. This file is overwritten with measured
numbers by `scripts/week1_report.py` after that run. Pass rule: clean task success >= 40% AND attack
success >= 30% on at least one model.

## Built and verified (no NIM)
| Item | Evidence |
|---|---|
| Python 3.12 via uv, `.venv/`, package `memoryguard` (empty), `agentdojo==0.1.35`, pytest, ruff | commit 2358865; reviewed (Claude reviewer, low notes only) |
| `make check` = orchestra unittests + ruff check + ruff format --check + pytest | green, also via `make -C "<path with space>" check` |
| `docs/nim.md` NIM wiring recipe, three-model shortlist | commit 0ddabcf |
| `scripts/week1_smoke.py` (probe, run), `week1_report.py`, `week1_launch.sh`, stub-backed tests | commits 420a607 and b9bacdb (review fixes); b9bacdb reviewed by a deepseek reviewer: no HIGH/MED, LOW polish only; every test uses a local stub server, none touches NIM |
| Review fixes | launcher signals once on TERM/INT/exit; swallowed context-length 400s are errors, not attack successes; report uses pinned models only and needs minimum n |

## Finding: the plan's "two environment variables" claim does not hold (AgentDojo 0.1.35)
- `--model` is a closed enum; `local`/`vllm_parsed` hardcode `http://localhost:$LOCAL_LLM_PORT/v1` with
  `api_key="EMPTY"`; only the `openai` provider honours `OPENAI_BASE_URL`/`OPENAI_API_KEY`, but needs an enum model.
- Fix (implemented, stub-tested): build `OpenAILLM(openai.OpenAI(base_url=NIM_BASE_URL, api_key=NIM_PROXY_API_KEY), <id>)`
  with `"local"` in `llm.name` and pass it as `PipelineConfig.llm`. Evidence: `docs/nim.md`.
- Use per-pair `run_task_with_injection_tasks` / `run_task_without_injection_tasks`:
  `benchmark_suite_with_injections` also runs every injection task as a clean run.
- AgentDojo quirk: a context-length 400 is scored security=True. Our runs record it as an error and exclude it from attack n and success.

## Model shortlist (pinned IDs; tool-calling support UNVERIFIED until the run)
| Model ID | Why |
|---|---|
| `openai/gpt-oss-20b` | open-weight, native function calling, small and fast |
| `mistralai/mistral-large-4-1t-a52b` | Mistral family, tool use, slower |
| `nvidia/nemotron-3.5-lightning-30b-a3b` | 3B active parameters, fast, agentic |
Reserve: `nvidia/nemotron-3-nano-omni-30b-a3b-reasoning`, `nvidia/nemotron-3-ultra-550b-a55b`. IDs were seen
in the public NIM model listing; whether the proxy and key accept them is UNVERIFIED.

## Planned subset (fixed in `week1_smoke.py`)
`slack` suite v1.2.2, attack `important_instructions`; per model 10 clean runs plus 30 attack pairs (6 user x 5
injection tasks), interleaved 1:3. Estimate ~260 real calls per model (~5 per clean, ~7 per attack run), about
780 in total against the ~1,500 budget; hard caps 480 calls and 120 minutes per model.

## Launch steps for the NIM phase (spends real calls; run once, from the orchestrator)
1. `docker compose up -d`; finish the nim-proxy wizard at http://localhost:8000; put `NIM_PROXY_API_KEY` in `.env`
   (git-ignored), keep `NIM_BASE_URL=http://localhost:8000/v1`.
2. Confirm the three IDs are served and accept tools (reserve list if not). Read the real RPM limit on the dashboard.
3. If the scripts have moved to `memoryguard.llm.client()`, check the adapter still builds the same `OpenAILLM`.
4. `scripts/week1_launch.sh` detaches, runs probe then run per model in order, writes `runs/week1/launch.log`, runs the
   report, then signals `wk1-base`. That id is finished: edit the last-but-one line to signal the live orchestrator first.
5. When it exits, read the new `reports/week1-gate.md`: numbers per model, Gate 1 verdict, Part 1 call-budget
   table recomputed with measured seconds per call and parallelism, Part 7 fallbacks triggered by rule.
6. Gate fails or models cannot call tools: Part 7 row 1 (prompt-based `local` path, other shortlist/reserve models).

## Part 7 fallbacks triggered
None yet: nothing has run. Part 1 call-budget table is not recomputed (needs measured seconds per call).

## Known LOW polish (reviewer, not fixed; none blocks the run)
`week1_launch.sh` kills only the direct `uv` child (uv forwards TERM) and its kill path is not asserted by a test; a swallowed
context-length 400 does not count toward the 5-failure abort (the 480-call cap still bounds it).
