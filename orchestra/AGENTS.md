# orchestra/

Local glue between Orca and the orchestrators. Protocol: `docs/orchestration.md`. Internals: `docs/design.md`.

- `orch.py`: one stdlib-only Python 3.9+ file. Decisions are pure functions (`tier_error`, `state_problems`,
  `wake_reasons`, `should_auto_arm`, `wake_text`); keep IO out of them and cover every change in `test_orch.py`.
- `tiers.json`: the only map from tier to agent/model/effort. Probe a model with a one-line prompt before adding it.
- Runtime files live in the git-ignored `.orchestra/`: `state/<id>.md|json`, `wake/<id>`, `log/<id>.log`, `run/`.
- Check: `make check`. Live view: `python3 orchestra/orch.py status`; waker logs: `.orchestra/log/<id>.log`.
- Wake text is typed into terminals: it must never carry shell metacharacters (`wake_text`, guarded by a test).
