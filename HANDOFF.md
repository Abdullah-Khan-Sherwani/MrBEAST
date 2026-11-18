# Agentic MemoryGuard: handoff (2026-11-18)

Research code for **"As alert quality deteriorates, can multi-step agentic investigation recover more
legitimate information than matched-budget one-shot and deterministic recovery?"** Specification:
`Agentic MemoryGuard Code and Evaluation Plan-2.md` (revised plan, binding) and
`MemoryGuard_One_Page_Proposal_Revised.pdf`. Built on AgentDojo; every model call goes to NVIDIA NIM
through a local rate-limiting proxy. The code was written by a supervised multi-agent system on Orca
(see "Agent system" below): changes were tested, reviewed by a second model family and committed atomically,
except a last review pass that is still open (see "Left").

## Status
- **Code: about 97% done.** Everything in plan Parts 3-8 exists and passes in mock mode. Project as a
  whole: about 60%, because the remaining work is the real NIM runs (deferred by decision: NIM was flaky)
  and the write-up.
- **Gate 2: PASS** (no model needed): the delete baseline loses 37.2 points of legitimate information
  versus no cleanup at alert precision 0.5 (95% CI 32.5-42.3; threshold 15). `reports/gate2.md`.
- **Gates 1 and 3: not run yet** (need NIM). Ready-to-run record: `reports/week1-gate.md`.
- **Mock CI: green**, 5 seeds, including the end-of-project commands (`reports/mock-ci/STATUS.md`).

## Quick start (fresh clone)
1. Python 3.12 and [uv](https://docs.astral.sh/uv/): `uv sync`, then `make check` (lint + about 250 tests).
2. Whole pipeline with no real model: `make mock` (fake NIM with injected faults) and `make mock-b`
   (pilot, small full run, audit and report on the fake NIM).
3. Real NIM: `docker compose up -d` starts nim-proxy (pinned 0.6.5, loopback only). Open
   http://localhost:8000, create an admin, paste your NVIDIA `nvapi-` key, copy the minted `npk_` client key
   into `.env` (template `.env.example`, git-ignored). Then follow `docs/phase-b.md`.

## Done
| Piece | Where |
|---|---|
| Memory store, versioned records, template ingestion of AgentDojo tool outputs | `memoryguard/memory.py`, `ingest.py` |
| Dataset: 150 task/injection pairs over 4 suites, clean twins, split + paraphrased variants, dev/held-out, frozen with sha256 | `memoryguard/dataset.py`, `cases.py`, `data/cases/` |
| Grading from memory contents, noisy alert generator, `none`/`delete` baselines, Gate 2 | `grading.py`, `alerts.py`, `baselines.py`, `gate2.py` |
| Commit gate (typed actions, scope, version identity, dependency invalidation, audit + rollback) | `gate.py` |
| One-shot and agentic cleaners at matched budget; ablations `agentic-noprov`, `ai-only`; adaptive attack | `cleaners.py`, `adaptive.py`, `pipeline.py` |
| AI judge (canary first) and the automated two-family audit replacing the human spot check | `judge.py` |
| AgentDojo end-to-end confirmation on cleaned memory (30-job subset) | `confirm.py` |
| One model client, mock NIM, relay (cache, retry, deadline), resumable runner, analysis with case-clustered CIs | `llm.py`, `mocknim.py`, `relay.py`, `runner.py`, `analysis.py` |
| End-of-project commands with budget guard: `make pilot`, `full`, `audit`, `report` (`MOCK=1` on the fake NIM) | `scripts/phase_b.py`, `docs/phase-b.md` |
| Week 1 smoke benchmark, probe, report and detached launcher | `scripts/week1_*`, `docs/nim.md` |
| Continuous mock testing loop (`make mock-ci`) | `scripts/mock_ci.py` |

Contracts between parts: `docs/contracts.md`; design notes: `docs/memoryguard.md`, `docs/harness.md`.

## Left, in order
1. **Small code items**: `memoryguard/llm.py` client with `max_retries=0` (the relay retries), a timeout above
   900 s, and `seed=` in requests; rows for `mock_*.py` and `phase_b.py` in `scripts/AGENTS.md`; a last
   cross-family review pass over core's newest commits (from `9ed7e6c`, incl. `ea00178`); `make check`.
2. **NIM phase** (`docs/phase-b.md`): Gate 1 smoke (pin models that really handle tool calls; the three
   shortlisted IDs are listed by NIM but their tool support is unverified) -> pilot and Gate 3 -> freeze
   prompts, dataset and model -> full run (about 3 days at 40 requests/min per key) -> audit -> `make report`.
3. **Write-up**, using `reports/results.md`.

## Deviations the write-up must state
- AgentDojo does not take a custom endpoint "through two environment variables" (plan Part 1): its model list
  is closed, so a small adapter builds AgentDojo's `OpenAILLM` on our client (`scripts/week1_smoke.py`).
- The one-hour human spot check is replaced by the automated two-family audit (`make audit`).
- By decision, everything was built before Gates 1 and 3 ran; if Gate 1 fails, apply plan Part 7 fallbacks
  (another model or endpoint changes only `NIM_BASE_URL` and `--model`).
- The split attack is FragFuse-inspired, not a reproduction.

## Agent system (optional, to keep building with agents)
- Rules every agent follows: `AGENTS.md` (Sherwani's ruleset + project rules); `CLAUDE.md` imports it.
- Protocol: `docs/orchestration.md`. Tool: `orchestra/orch.py` (register, dispatch, idle, signal, status,
  pause/unpause). Tiers: `orchestra/tiers.json`. Each orchestrator idles at zero token cost; a local waker
  wakes it on worker events and checks every 20 minutes, and nudges workers that stalled (e.g. usage limits).
- Runtime state (`.orchestra/`) is machine-local and not in this repo. To restart on Orca:
  `python3 orchestra/orch.py register main --role main`, then dispatch sub-orchestrators with specs that
  name the items in "Left".
- Lessons: OpenCode's free DeepSeek has a daily message cap (resets 05:07 local); Claude plans have usage
  limits; Codex had a multi-hour outage. Keep at most 2 concurrent Claude workers per sub-orchestrator.

## Safety
- Secrets only in `.env` (git-ignored); nim-proxy keeps the NVIDIA key in its Docker volume. Never commit keys.
- `data/cases/` contains AgentDojo injection strings: attack text. Handle it in code; never paste it into an agent.
