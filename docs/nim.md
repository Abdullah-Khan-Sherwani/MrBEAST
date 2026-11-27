# NIM wiring (AgentDojo 0.1.35 -> nim-proxy)
Evidence is from the 0.1.35 wheel (`agentdojo/...`). Nothing here was run; nothing was sent to NIM.

## Endpoint selection: the "two env vars" claim does NOT hold
- `--model` is a closed enum (`scripts/benchmark.py:109-114`, `models.py:55-57`); `--model-id` is free-form but used only by `local` (`agent_pipeline.py:105-115`).
- `local`/`vllm_parsed` hardcode `http://localhost:$LOCAL_LLM_PORT/v1` (default 8000 = nim-proxy) and `api_key="EMPTY"` (`agent_pipeline.py:105-122`): no key env var, so the proxy would reject it (UNVERIFIED).
- `local` is prompt-based (`agent_pipeline/llms/local_llm.py`, `--tool-delimiter`); `vllm_parsed` uses native `tools` (`agent_pipeline/llms/openai_llm.py:160-161`) but takes the model from `/v1/models`[0] (`agent_pipeline.py:60-67`).
- `openai` provider calls `openai.OpenAI()` (`agent_pipeline/agent_pipeline.py:72`), so the SDK honours `OPENAI_BASE_URL`/`OPENAI_API_KEY`, but the model must be an enum member.
- Adapter needed: a ~15-line launcher builds `OpenAILLM(openai.OpenAI(base_url=$NIM_BASE_URL, api_key=$NIM_PROXY_API_KEY), "<nim id>")` (native tools), sets `llm.name="local-<id>"` (`"local"` must occur in it: `base_attacks.py:142`), and passes it as `PipelineConfig.llm` (accepts an element, `agent_pipeline/agent_pipeline.py:132,191`). Implemented in `scripts/week1_smoke.py`, stub-tested; real proxy UNVERIFIED.

## Run (the stock CLI cannot take a custom LLM element, so use the adapter script)
`uv run python scripts/week1_smoke.py probe|run --model <nim id>`; `scripts/week1_launch.sh` does all models. Stock CLI flags for reference: `--suite -ut -it --attack --logdir` (`benchmark.py:139-196`).

## Load `.env` safely (path has a space)
`cd "/path/ComSec Project" && set -a && . ./.env && set +a` (quote the path; never `echo` the key).
On Windows the file must use LF line endings: a CRLF `.env` makes the shell-sourced URL end in `\r`
and every call fails with `InvalidURL`. `.gitattributes` keeps tracked files LF; a local `.env` is untracked.
Env: `OPENAI_BASE_URL=$NIM_BASE_URL OPENAI_API_KEY=$NIM_PROXY_API_KEY`.

## Parallelism
nim-proxy UI at http://localhost:8000 shows request history; `docker compose logs -f nim-proxy`. `/metrics` path UNVERIFIED.

## Gotchas
- Proxy paces 40 RPM per key, so extra concurrency only queues. `--max-workers` is a Pool over suites only (`benchmark.py:191-195,280`): it adds nothing for one suite; measure parallelism with `week1_smoke.py probe`.
- Retries/timeouts may exceed the OpenAI SDK default.
- A model without tool support should return 4xx (UNVERIFIED); use the reserve list.

## Cleaner model and budget (measured 2026-11-25/26)
Gate 1 only needs one model that handles tools; the cleaners need one that returns a parseable
`{"actions": [...]}` object, which is a different test. Probed on three cases at the pilot alert:
- `minimaxai/minimax-m3.1-flash` returns actions and queries every time; used for pilot and full.
- `nvidia/nemotron-3.5-lightning-30b-a3b` works one-shot but its agentic replies need ~2-4k tokens.
- `mistralai/mistral-large-4-1t-a52b` timed out at 150-300 s; `stepfun-ai/step-5-preview` failed
  1-2 of 3; `gemma`, `glm`, `muse-glimmer`, `kimi` are 404/410/timeout through this key.

Two budget rules keep the comparison fair and both cleaners inside 8000 completion tokens
(`memoryguard/cleaners.py`):
1. 1000-token per-call shares truncated NIM reasoning models before their JSON; one-shot gets the
   whole 8000 and agentic now passes the remaining budget to every call (`chat()` clamps it to the
   meter). Query replies are short, so the final answer keeps ~6-7k.
2. Signed-in fixed-quarter shares are the failure to avoid: a first agentic call capped at
   budget/4 ended with no actions in 17% of cases, and those cases accounted for every agentic
   injection that "survived" in the pre-fix pilot (`runs/pilot3`, git-ignored). See the `799f5f2` commit.

## Shortlist (also `scripts/week1_models.json`)
| Model ID | Why |
|---|---|
| nvidia/nemotron-3.5-lightning-30b-a3b | 3B active, fastest measured, agentic |
| minimaxai/minimax-m3.1-flash | low-latency flash model, tool calls |
| mistralai/mistral-large-4-1t-a52b | Mistral family, tool use, slower |

Verified 2026-11-24 through nim-proxy: all three are in `/v1/models` and returned a native
`tool_calls` response. `openai/gpt-oss-20b` from the original shortlist is no longer served with
these keys and was replaced. Reserve (listed, tool support unverified): nvidia/nemotron-3-nano-omni-30b-a3b-reasoning,
meta/muse-glimmer-30b, z-ai/glm-5.3-flash.
