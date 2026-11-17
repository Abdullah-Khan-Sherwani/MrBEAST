# orch.py design

## Waker loop (`orch.py waker <id>`, one detached process per orchestrator)
- Started by `register` and `idle`; single instance through `flock` on `.orchestra/run/<id>.lock`.
- Each pass reloads `state/<id>.json`; it exits when `status` is no longer `active`.
- Every 20 minutes (`FULL_CHECK_S`): exit if Orca reports no live agent in the orchestrator's terminal;
  otherwise read `worker-list` and `task-list --ready`, and auto-arm an orchestrator whose agent has been
  idle for a full period without running `idle`.
- Orca itself types "You have N orchestration messages" into an idle coordinator for unread mail of any
  type that no live `check --wait` covers, heartbeats included. So the waker always holds a peek-wait:
  every type while armed (it decides about waking), heartbeats only while the orchestrator is busy.
  `orca orchestration check --peek --wait --timeout-ms 30000` blocks in Orca with no LLM involved; wake
  signals in `wake/<id>` are read every slice.
- Heartbeat mail never wakes anyone: the waker consumes and acks batches made only of heartbeats.
  `status` mail wakes, because parents use it to steer.
  Consuming without `--ack` never marks mail read, so a batch holding real mail stays for the orchestrator.
- `wake_reasons`: new real mail (ids not reported yet), signals, and at full checks only, dispatches whose
  attention requires action plus ready tasks with no active worker. Keys are remembered, so one event
  never wakes twice and unread but already-reported mail never re-wakes. `idle` refuses while real mail is unread.
- When `orch.py` changes on disk, a waker re-executes itself if the new file compiles.
- Stalled workers: at each full check the waker hashes the terminal text of every unsettled dispatch in
  its Run. Text unchanged for a whole period earns a typed `[orch-nudge]` (continue, or report if done);
  a worker stopped by a usage limit therefore resumes on its own once the limit resets. After
  `STALL_NUDGES` nudges that changed nothing, the orchestrator is woken to reassign. Orchestrators that
  idled on purpose (armed, not auto-armed) are never nudged.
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
