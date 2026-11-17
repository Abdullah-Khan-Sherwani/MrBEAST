# orch.py design

## Waker loop (`orch.py waker <id>`, one detached process per orchestrator)
- Started by `register` and `idle`; single instance through `flock` on `.orchestra/run/<id>.lock`.
- Each pass reloads `state/<id>.json`; it exits when `status` is no longer `active`.
- Every 20 minutes (`FULL_CHECK_S`): exit if Orca reports no live agent in the orchestrator's terminal;
  otherwise read `worker-list` and `task-list --ready`, and auto-arm an orchestrator whose agent has been
  idle for a full period without running `idle`.
- While armed: `orca orchestration check --peek --wait --types <wake types> --timeout-ms 30000` blocks
  in Orca, no LLM involved, until relevant mail arrives; wake signals in `wake/<id>` are read every slice.
- `wake_reasons`: new mail (ids not reported yet), signals, and at full checks only, dispatches whose
  attention requires action plus ready tasks with no active worker. Keys are remembered, so one event
  never wakes twice and unread but already-reported mail never re-wakes.
- Wake: `orca terminal send --terminal <handle> --text "[orch-wake <id>] …" --enter`, only when Orca reports
  a live agent there; then `armed=false` until the orchestrator runs `idle` again.

## Why
- Orca already provides the mailbox, supervised workers, liveness and scheduled automations; `orch.py` adds
  only idle/wake bookkeeping. No daemon framework, database or dependency.
- Waking through terminal input works for every agent TUI (Claude, Codex, OpenCode) and is how Orca itself
  injects dispatches.
- Revival belongs to Orca (`due` as an automation precheck) and to parents (retry of a dead sub). A waker
  never outlives its agent's terminal, and its text is shell-inert even if a bare shell ever receives it.

## State files
- `<id>.md`, written by the orchestrator: Plan, Completed, Pending, Progress, Next on wake. `idle` requires
  every section and a save after the last wake.
- `<id>.json`, written by `orch.py` under a lock: run, terminal handle, pane key, session id, own task and
  dispatch ids, assignments (tier, task, dispatch, effective launch), armed, woken_at, last_wake, reported keys.
