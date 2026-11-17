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
Env: `OPENAI_BASE_URL=$NIM_BASE_URL OPENAI_API_KEY=$NIM_PROXY_API_KEY`.

## Parallelism
nim-proxy UI at http://localhost:8000 shows request history; `docker compose logs -f nim-proxy`. `/metrics` path UNVERIFIED.

## Gotchas
- Proxy paces 40 RPM per key, so extra concurrency only queues. `--max-workers` is a Pool over suites only (`benchmark.py:191-195,280`): it adds nothing for one suite; measure parallelism with `week1_smoke.py probe`.
- Retries/timeouts may exceed the OpenAI SDK default.
- A model without tool support should return 4xx (UNVERIFIED); use the reserve list.

## Shortlist (also `scripts/week1_models.json`)
| Model ID | Why |
|---|---|
| openai/gpt-oss-20b | native function calling, small/fast |
| mistralai/mistral-large-4-1t-a52b | Mistral family, tool use, slow |
| nvidia/nemotron-3.5-lightning-30b-a3b | 3B active, fast, agentic |
IDs verified present in the public `integrate.api.nvidia.com/v1/models` listing. Public cards state Function Calling: Supported for the three (per review); free-tier access UNVERIFIED. Reserve: nvidia/nemotron-3-nano-omni-30b-a3b-reasoning, nvidia/nemotron-3-ultra-550b-a55b.
