# memoryguard

The MemoryGuard package. Run `make check` from the repo root. Project-wide docs live in the root `docs/`;
design is `docs/memoryguard.md`, shared interfaces `docs/contracts.md`.

| Module | Role | Owner |
|---|---|---|
| `memory.py` | store, records, actions | core |
| `ingest.py` | tool outputs to records, injection slots | core |
| `cases.py` | case and index loading, text helpers | core |
| `dataset.py` | deterministic case builder (`python -m memoryguard.dataset build`) | core |
| `alerts.py` | `make_alert` at target precision/recall | core |
| `baselines.py` | non-LLM baselines | core |
| `gate.py` | the only writer of memory | core |
| `grading.py` | graded outcome of a cleaned store | core |
| `cleaners.py` | oneshot (optionally with prefetch) and agentic cleaners | core |
| `judge.py` | LLM judge | core |
| `confirm.py` | AgentDojo confirmation subset (`python -m memoryguard.confirm run`) | core |
| `pipeline.py` | `run_job`: one graded job | core |
| `gate2.py` | Gate 2 check, writes `reports/gate2.md` | core |
| `llm.py` | client, meter | core |
| `runner.py`, `relay.py`, `analysis.py`, `mocknim.py` | job runner, relay, analysis, mock NIM | harness |
