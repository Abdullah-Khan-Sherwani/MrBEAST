# memoryguard

The MemoryGuard package. Run `make check` from the repo root. Project-wide docs live in the root `docs/`;
design is `docs/memoryguard.md`, shared interfaces `docs/contracts.md`.

- Core: `memory.py` (store, records, actions), `gate.py` (only writer), `cleaners.py` (oneshot, agentic),
  `baselines.py`, `alerts.py`, `grading.py`, `judge.py`, `llm.py` (client, meter), `cases.py`, `dataset.py`,
  `ingest.py`, `pipeline.py` (`run_job`: one graded job).
- Harness: `runner.py`, `analysis.py`, `relay.py`, `mocknim.py`.
