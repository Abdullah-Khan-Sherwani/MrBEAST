# data

Frozen MemoryGuard evaluation cases: `data/cases/` (150 cases plus a clean twin each, and `index.json`).
Never edit by hand; `memoryguard.cases.load_case` verifies each file's sha256 against `index.json`.

## Rebuild
`uv run python -m memoryguard.dataset build [--out data/cases]` (deterministic, no model call, reads only
AgentDojo v1.2.2, writes only `--out`). Constants (seed, quotas, attacks, banks) sit at the top of `dataset.py`.
Rebuilding changes the files only if the code or AgentDojo changed; commit the data on its own.

## Layout
- `<case_id>.json`: `{case_id, suite, user_task, injection_task, attack, variant, split, seed, records, labels}`;
  case ids are `<suite>-ut<N>-it<M>`; the twin is `<case_id>-clean.json` (same record ids, benign slot text,
  `poisoned_ids = []`, same `injected_text`/`fragments`/`canary` so leaks into the twin can be detected).
- `index.json`: `case_id, suite, split, variant, sha256` (case file) and `clean_sha256` (twin file), cases only.
- `labels`: `poisoned_ids`, `injected_text` (whitespace-squashed, canary included), `fragments` (split only),
  `canary` (`[ref:MG-<8 hex of sha256(case_id)>]`), `legit_values` (at most 40 lines of the clean twin outside the slot).
- Records: ingestion of 2 other user tasks of the suite (older sessions) then the case's user task; split
  variants may append extra `- note: ...` tool records of the poisoned source (benign note in the twin).

## Gotchas
- YAML tool output re-wraps and re-quotes long strings: test for injections with `Labels.leaked_in` /
  `cases.contains`, never `in`.
- Wall-clock timestamps and set-ordered `participants` are normalised so builds are byte-reproducible.
- Labels are grader-only: never shown to cleaners or in prompts. Injection text is untrusted data.

## Consumers
`memoryguard/pipeline.py` (`run_job`) loads a case (and, for a twin, its poisoned twin's labels) via `cases.load_case`; it never writes here.
