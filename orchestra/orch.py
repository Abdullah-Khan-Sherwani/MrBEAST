#!/usr/bin/env python3
"""orch.py: lets Orca orchestrators go idle without spending tokens.

An orchestrator saves its state file, runs `orch.py idle <id>` and ends its turn.
A detached waker then blocks on the orchestrator's Orca mailbox and on wake
signals, and every 20 minutes runs a full local check (terminal, workers, ready
tasks). Only actionable findings make it type a wake prompt into the
orchestrator's terminal; no LLM runs while waiting. See orchestra/docs/design.md.
"""
import argparse
import fcntl
import hashlib
import json
import os
import py_compile
import re
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
RT = ROOT / ".orchestra"
ORCA = shutil.which("orca") or "/usr/local/bin/orca"
FULL_CHECK_S = 20 * 60  # the mandatory 20-minute wake-up check
TICK_S = 30  # mailbox waits are sliced so wake signals are seen within this
BLOCKED_S = 3  # retry pace while real mail the orchestrator must ack sits ahead of housekeeping mail
HOUSEKEEPING = ("heartbeat",)  # never wakes anyone; the waker acks it. "status" can carry steering, so it wakes
SECTIONS = ("## Plan", "## Completed", "## Pending", "## Progress", "## Next on wake")
ACTIVE_DISPATCH = {"pending", "dispatched"}
BUSY_AGENT_STATES = {"working", "blocked", "waiting"}
KEEP_KEYS = 500
STALL_NUDGES = 3  # nudges with no visible change at all before the orchestrator is asked to reassign
NUDGE_TEXT = ("[orch-nudge] Your dispatched task shows no progress for 20 minutes and you have not sent "
              "worker_done. If a usage or rate limit stopped you and it has reset, continue from where you "
              "left off. If you are finished, send worker_done now. If you are blocked, send an escalation.")
ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,31}$")
UNSAFE = re.compile(r"[^A-Za-z0-9 .,:_/#@=+'\[\]-]")  # wake text must stay inert if a shell ever reads it
TEMPLATE = """# {id}: {role} orchestrator state
Rewrite sections in place and keep them short. `orch.py idle` refuses until this file is saved again since you last idled or were woken.

## Plan

## Completed

## Pending

## Progress

## Next on wake
"""


# ---------- decisions (pure, unit-tested) ----------

def tier_error(tiers, name, role):
    tier = tiers.get(name)
    if tier is None:
        return f"unknown tier {name!r}; run `orch.py tiers`"
    if role not in tier["roles"]:
        return f"tier {name!r} is for {'/'.join(tier['roles'])}, not {role}"
    if tier.get("disabled"):
        return f"tier {name!r} is disabled: {tier['disabled']}"
    return None


def state_problems(text, mtime, since):
    """`since`: the later of the last wake and the last idle, so every turn ends with a save."""
    if text is None:
        return ["state file missing"]
    problems = [f"missing section {s!r}" for s in SECTIONS if s not in text]
    if since and mtime < since:
        problems.append("not updated since you last went idle or were woken")
    return problems


def wake_reasons(reported, mail, signals, obs):
    """Reasons to wake, and dedupe keys, for things not yet reported to the orchestrator."""
    seen = set(reported)
    reasons, keys = [], []

    def add(key, text):
        if key not in seen:
            seen.add(key)
            keys.append(key)
            reasons.append(text)

    for m in mail:
        if m.get("type") not in HOUSEKEEPING:
            add(m["id"], f"{m.get('type')}: {(m.get('subject') or '')[:80]}")
    reasons += [f"signal: {s[:120]}" for s in signals]
    if obs:
        workers = obs.get("workers", [])
        for w in workers:
            att = (w.get("projection") or {}).get("attention") or {}
            if att.get("requiresAction"):
                cats = ",".join(att.get("categories", []))
                add(f"attn:{w.get('dispatchId')}:{cats}", f"dispatch {w.get('dispatchId')} needs action ({cats})")
        for d in obs.get("stalled", []):
            add(f"stall:{d}", f"dispatch {d} made no progress after {STALL_NUDGES} nudges; reassign it")
        ready = sorted(t["id"] for t in obs.get("ready", []))
        if ready and not any(w.get("dispatchStatus") in ACTIVE_DISPATCH for w in workers):
            add("ready:" + ",".join(ready), f"{len(ready)} ready task(s) and no active worker")
    return reasons, keys


def stall_decisions(rows, tails, memory, idle_handles):
    """Per unsettled dispatch, compare its terminal text with the previous full check.
    Returns (nudge, escalate, memory'): unchanged text earns a nudge, and after STALL_NUDGES nudges
    that changed nothing, an escalation. Deliberately idle orchestrators are never nudged."""
    nudge, escalate, new = [], [], {}
    for w in rows:
        d, h = w.get("dispatchId"), tails.get(w.get("dispatchId"))
        if w.get("dispatchStatus") not in ACTIVE_DISPATCH or h is None or w.get("agentTerminalHandle") in idle_handles:
            continue
        prev = memory.get(d) or {}
        n = prev.get("nudges", 0) if prev.get("hash") == h else 0
        if prev.get("hash") == h:
            if n < STALL_NUDGES:
                nudge.append(d)
                n += 1
            else:
                escalate.append(d)
        new[d] = {"hash": h, "nudges": n}
    return nudge, escalate, new


def housekeeping_only(batch):
    return bool(batch) and all(m.get("type") in HOUSEKEEPING for m in batch)


def should_auto_arm(st, agent_state, now):
    """An orchestrator that went idle without `orch idle` is armed after a full period."""
    since = max(st.get("woken_at") or 0, st.get("registered_at") or 0)
    return not st.get("armed") and agent_state not in BUSY_AGENT_STATES and now - since >= FULL_CHECK_S


def wake_text(oid, reasons, auto_armed):
    note = " (auto-armed: next time save state and run orch.py idle)" if auto_armed else ""
    body = UNSAFE.sub(" ", "; ".join(reasons))[:600]
    return (f"[orch-wake {oid}] {body}{note}. Next: run python3 orchestra/orch.py resume {oid} "
            f"and follow docs/orchestration.md On wake")


# ---------- local IO ----------

def stamp(t=None):
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(t or time.time()))


def paths(oid):
    return {"md": RT / "state" / f"{oid}.md", "json": RT / "state" / f"{oid}.json",
            "wake": RT / "wake" / oid, "log": RT / "log" / f"{oid}.log",
            "pid": RT / "run" / f"{oid}.pid", "lock": RT / "run" / f"{oid}.lock"}


def die(msg):
    sys.exit(f"orch: {msg}")


def read_json(p):
    try:
        return json.loads(Path(p).read_text())
    except (OSError, ValueError):
        return None


def update(oid, fn):
    """Locked read-modify-write of the tool-owned state JSON."""
    p = paths(oid)["json"]
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(f"{p}.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        st = read_json(p) or {}
        fn(st)
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(st, indent=1))
        os.replace(tmp, p)
    return st


def load(oid):
    return read_json(paths(oid)["json"]) or die(f"{oid} is not registered; run `orch.py register {oid}` first")


def log(oid, msg):
    p = paths(oid)["log"]
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "a") as f:
        f.write(f"{stamp()} {msg}\n")


def take_signals(oid):
    p = paths(oid)["wake"]
    taken = p.with_name(p.name + ".taking")
    try:
        os.replace(p, taken)
    except OSError:
        return []
    lines = [s.strip() for s in taken.read_text().splitlines() if s.strip()]
    taken.unlink()
    return lines


def waker_pid(oid):
    try:
        pid = int(paths(oid)["pid"].read_text())
        os.kill(pid, 0)
    except (OSError, ValueError):
        return None
    cmd = subprocess.run(["ps", "-p", str(pid), "-o", "command="], capture_output=True, text=True).stdout
    return pid if f"waker {oid}" in cmd else None  # guards against PID reuse


def ensure_waker(oid):
    pid = waker_pid(oid)
    if pid:
        return pid
    p = paths(oid)
    for d in (p["log"].parent, p["pid"].parent):
        d.mkdir(parents=True, exist_ok=True)
    with open(p["log"], "a") as out:
        proc = subprocess.Popen([sys.executable, str(Path(__file__).resolve()), "waker", oid], cwd=ROOT,
                                stdin=subprocess.DEVNULL, stdout=out, stderr=out, start_new_session=True)
    return proc.pid


# ---------- Orca ----------

def orca(*args, timeout=120):
    try:
        p = subprocess.run([ORCA, *args, "--json"], capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as e:
        return {"ok": False, "error": {"code": "local", "message": str(e)}}
    try:
        return json.loads(p.stdout)
    except ValueError:
        return {"ok": False, "error": {"code": "unparsable", "message": (p.stdout + p.stderr)[-400:]}}


def result(r):
    return r.get("result") or {}


def find(obj, key):
    """First value stored under `key` anywhere in a nested Orca receipt."""
    if isinstance(obj, dict):
        if key in obj:
            return obj[key]
        obj = list(obj.values())
    if isinstance(obj, list):
        for v in obj:
            hit = find(v, key)
            if hit is not None:
                return hit
    return None


def terminal_has_agent(handle):
    r = orca("terminal", "show", "--terminal", handle)
    term = result(r).get("terminal") or {}
    return bool(r.get("ok")) and bool(term.get("agentIdentity")) and term.get("connected") is not False


def agent_state(pane_key):
    for wt in result(orca("worktree", "ps")).get("worktrees", []):
        for a in wt.get("agents", []):
            if a.get("paneKey") == pane_key:
                return a.get("state")
    return None


def mailbox(st):
    return ["orchestration", "check", "--run", st["run_id"], "--terminal", st["handle"]]


def peek_mail(st, wait_s, types=None):
    """Unread mail without marking it read. A live `--wait` also stops Orca's own idle-terminal
    nudge for the types it covers (all types when `types` is None)."""
    args = mailbox(st) + ["--peek"] + (["--types", ",".join(types)] if types else [])
    if wait_s:
        args += ["--wait", "--timeout-ms", str(wait_s * 1000)]
    r = orca(*args, timeout=wait_s + 60)
    return bool(r.get("ok")), result(r).get("messages") or []


def ack_housekeeping(st):
    """Ack leading heartbeat/status-only batches. False when a batch holding real mail is ahead:
    only the orchestrator may ack that one. Consuming without ack never marks mail read."""
    for _ in range(20):
        res = result(orca(*mailbox(st)))
        batch = res.get("messages") or []
        if not batch:
            return True
        if not housekeeping_only(batch):
            return False
        orca(*mailbox(st), "--ack", res["deliveryId"])
    return False


def tail_hash(handle):
    r = orca("terminal", "read", "--terminal", handle)
    lines = (result(r).get("terminal") or {}).get("tail")
    if not r.get("ok") or lines is None:
        return None
    text = re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", "\n".join(lines))
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def deliberately_idle_handles():
    states = [read_json(p) or {} for p in (RT / "state").glob("*.json")]
    return {s.get("handle") for s in states if s.get("armed") and not s.get("auto_armed")}


def nudge_stalled(oid, st, workers):
    """Nudge workers whose terminal text stood still for a whole period; return the ones to escalate."""
    live = [w for w in workers if w.get("dispatchStatus") in ACTIVE_DISPATCH and w.get("agentTerminalHandle")]
    tails = {w["dispatchId"]: tail_hash(w["agentTerminalHandle"]) for w in live}
    nudge, escalate, memory = stall_decisions(live, tails, st.get("stall") or {}, deliberately_idle_handles())
    handles = {w["dispatchId"]: w["agentTerminalHandle"] for w in live}
    for d in nudge:
        if terminal_has_agent(handles[d]):
            r = orca("terminal", "send", "--terminal", handles[d], "--text", NUDGE_TEXT, "--enter")
            log(oid, f"nudged stalled {d}: {'ok' if r.get('ok') else r.get('error')}")
    update(oid, lambda s: s.update(stall=memory))
    return escalate


def observe(st):
    w = orca("orchestration", "worker-list", "--run", st["run_id"], "--limit", "100")
    t = orca("orchestration", "task-list", "--run", st["run_id"], "--ready", "--brief")
    return {"workers": result(w).get("workers", []), "ready": result(t).get("tasks", [])}


# ---------- commands ----------

def cmd_register(a):
    if not ID_RE.match(a.id):
        die("id: lowercase letters, digits and dashes, at most 32 chars")
    if a.role == "sub" and not a.parent:
        die("--parent is required for a sub-orchestrator")
    handle = os.environ.get("ORCA_TERMINAL_HANDLE") or die("run this inside an Orca terminal")
    old = read_json(paths(a.id)["json"]) or {}
    if old.get("status") == "active" and old.get("handle") not in (None, handle) and terminal_has_agent(old["handle"]):
        die(f"{a.id} is still live in terminal {old['handle']}; refusing to run two. If that agent is stuck, "
            f"close it first: orca terminal close --terminal {old['handle']}")
    run_id = old.get("run_id")
    if run_id:  # revived or retried orchestrator: take its Run back
        r = orca("orchestration", "run-use", "--id", run_id)
        if not r.get("ok"):
            die(f"run-use {run_id} failed: {r.get('error')}")
    else:
        cur = result(orca("orchestration", "run-current")).get("run") or {}
        if cur.get("coordinator_handle") == handle:
            run_id = cur["id"]
        else:
            r = orca("orchestration", "run-create", "--objective", a.objective or f"{a.id}: {a.role} orchestrator")
            run_id = (result(r).get("run") or {}).get("id") or die(f"run-create failed: {r.get('error')}")

    def reg(s):
        s.update(id=a.id, role=a.role, parent=a.parent or s.get("parent"), run_id=run_id, handle=handle,
                 pane_key=os.environ.get("ORCA_PANE_KEY"), session=os.environ.get("CLAUDE_CODE_SESSION_ID"),
                 task_id=a.task or s.get("task_id"), dispatch_id=a.dispatch or s.get("dispatch_id"),
                 status="active", armed=False, registered_at=time.time(), revive_requested_at=None)
        s.setdefault("assignments", [])
        s.setdefault("reported", [])

    update(a.id, reg)
    md = paths(a.id)["md"]
    if not md.exists():
        md.write_text(TEMPLATE.format(id=a.id, role=a.role))
    print(f"registered {a.id} ({a.role}) run={run_id} terminal={handle} waker={ensure_waker(a.id)}; "
          f"state file {md.relative_to(ROOT)}")


def role_header(parent, role, sub):
    if role == "sub":
        return (f"ROLE: sub-orchestrator `{sub}` (parent `{parent}`). First run `python3 orchestra/orch.py "
                f"register {sub} --role sub --parent {parent} --task <Task ID> --dispatch <Dispatch ID>` with the "
                "IDs from the preamble above, then follow docs/orchestration.md (Sub-orchestrators). Never wait "
                "inside a turn; idle with orch.py idle.\n\n")
    return (f"ROLE: worker for `{parent}`. Do this task yourself and never dispatch sub-workers. "
            "Follow AGENTS.md and docs/orchestration.md (Workers).\n\n")


def cmd_dispatch(a):
    st = load(a.id)
    role = "sub" if a.sub else "worker"
    tiers = json.loads((HERE / "tiers.json").read_text())["tiers"]
    err = tier_error(tiers, a.tier, role)
    if err:
        die(err)
    if a.sub and not ID_RE.match(a.sub):
        die("--sub id: lowercase letters, digits and dashes")
    tier = tiers[a.tier]
    args = ["orchestration", "worker-start", "--run", st["run_id"], "--worktree", "current", "--agent", tier["agent"]]
    if "model" in tier:
        args += ["--model", tier["model"]]
    if "effort" in tier:
        args += ["--effort", tier["effort"]]
    if a.task:
        args += ["--task", a.task] + (["--retry-of", a.retry_of] if a.retry_of else [])
    else:
        spec = a.spec if a.spec is not None else Path(a.spec_file).read_text()
        args += ["--spec", role_header(a.id, role, a.sub) + spec]
        if a.title:
            args += ["--task-title", a.title]
    r = orca(*args, timeout=600)
    if not r.get("ok"):
        print(json.dumps(r, indent=1))
        die("worker-start failed; never relaunch blindly: read failedStage/residualResources first")
    dispatch_id = find(result(r), "dispatchId")
    worker = result(orca("orchestration", "worker-show", "--dispatch", dispatch_id)).get("worker") or {}
    rec = {"task_id": find(result(r), "taskId"), "dispatch_id": dispatch_id,
           "terminal": worker.get("agentTerminalHandle"), "tier": a.tier, "role": role, "sub": a.sub,
           "title": a.title, "launch": ((worker.get("startOptions") or {}).get("launch") or {}).get("effective"),
           "at": stamp()}
    update(a.id, lambda s: s.setdefault("assignments", []).append(rec))
    print(json.dumps(rec))


def cmd_idle(a):
    st = load(a.id)
    md = paths(a.id)["md"]
    text = md.read_text() if md.exists() else None
    since = max(st.get("woken_at") or 0, st.get("armed_at") or 0)
    problems = state_problems(text, md.stat().st_mtime if text is not None else 0, since)
    if problems:
        die(f"not idle; save state first ({md.relative_to(ROOT)}): " + "; ".join(problems))
    unread = [m for m in peek_mail(st, 0)[1] if m.get("type") not in HOUSEKEEPING]
    if unread:
        die(f"not idle; {len(unread)} unread message(s): process them with `orca orchestration check "
            "--json`, then ack with --ack <deliveryId>")
    ack_housekeeping(st)
    update(a.id, lambda s: s.update(armed=True, auto_armed=False, armed_at=time.time()))
    print(f"{a.id} is idle. Waker pid {ensure_waker(a.id)} wakes you on worker events, signals and its "
          "20-minute check. End your turn now.")


def wake(oid, st, reasons, keys):
    """Returns "sent", "busy" (already awake: disarmed, nothing typed) or "failed"."""
    if not terminal_has_agent(st["handle"]):
        log(oid, "wake skipped: no live agent in the orchestrator terminal")
        return "failed"
    if agent_state(st.get("pane_key")) in BUSY_AGENT_STATES:  # e.g. woken by the user; idle refuses unread mail
        update(oid, lambda s: s.update(armed=False))
        log(oid, "orchestrator already active: disarmed without typing a wake")
        return "busy"
    r = orca("terminal", "send", "--terminal", st["handle"], "--text",
             wake_text(oid, reasons, st.get("auto_armed")), "--enter")
    if not r.get("ok"):
        log(oid, f"wake send failed: {r.get('error')}")
        return "failed"
    t = time.time()

    def mark(s):
        s.update(armed=False, auto_armed=False, woken_at=t, last_wake=reasons)
        s["reported"] = (s.get("reported", []) + keys)[-KEEP_KEYS:]

    update(oid, mark)
    log(oid, "woke: " + " | ".join(reasons))
    return "sent"


def cmd_waker(a):
    oid = a.id
    p = paths(oid)
    p["lock"].parent.mkdir(parents=True, exist_ok=True)
    lock = open(p["lock"], "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return  # another waker already serves this orchestrator
    p["pid"].write_text(str(os.getpid()))
    signal.signal(signal.SIGHUP, signal.SIG_IGN)
    log(oid, f"waker {os.getpid()} started")
    me = Path(__file__).resolve()
    code_mtime = me.stat().st_mtime
    last_full = 0.0
    while True:
        if me.stat().st_mtime != code_mtime:  # orch.py upgraded: re-exec unless the new code is broken
            code_mtime = me.stat().st_mtime
            try:
                py_compile.compile(str(me), doraise=True)
                log(oid, "orch.py changed: waker re-executes itself")
                os.execv(sys.executable, [sys.executable, str(me), "waker", oid])
            except py_compile.PyCompileError as e:
                log(oid, f"orch.py changed but does not compile; keeping old code: {e.msg[:200]}")
        st = read_json(p["json"]) or {}
        if st.get("status") != "active":
            log(oid, f"status {st.get('status')}: waker exits")
            return
        obs = None
        if time.time() - last_full >= FULL_CHECK_S:
            last_full = time.time()
            if not terminal_has_agent(st["handle"]):
                log(oid, "terminal or agent gone: waker exits (main: Orca automation revives; sub: parent retries)")
                return
            obs = observe(st)
            obs["stalled"] = nudge_stalled(oid, st, obs["workers"])
            if should_auto_arm(st, agent_state(st.get("pane_key")), time.time()):
                st = update(oid, lambda s: s.update(armed=True, auto_armed=True))
                log(oid, "auto-armed: idle for a full period without orch.py idle")
        armed = st.get("armed")
        # Armed: wait on every type, so Orca's own nudge never double-wakes. Busy: cover only housekeeping.
        ok, mail = peek_mail(st, TICK_S, None if armed else HOUSEKEEPING)
        if any(m.get("type") in HOUSEKEEPING for m in mail) and not ack_housekeeping(st):
            time.sleep(BLOCKED_S)
        if not armed:
            if not ok:
                time.sleep(TICK_S)
            continue
        signals = take_signals(oid)
        reasons, keys = wake_reasons(st.get("reported", []), mail, signals, obs)
        outcome = wake(oid, st, reasons, keys) if reasons else None
        if outcome == "sent":
            continue
        if signals:
            send_signal(oid, signals)  # not delivered: keep them for the next wake
        if outcome == "busy":
            continue
        if reasons or not ok or any(m.get("type") not in HOUSEKEEPING for m in mail):
            time.sleep(TICK_S)  # already-reported unread mail returns at once: don't spin


def cmd_due(a):
    """Orca automation precheck: exit 0 only when orchestrator <id> must be revived."""
    st = read_json(paths(a.id)["json"])
    if not st or st.get("status") != "active":
        sys.exit(1)
    if terminal_has_agent(st["handle"]):
        if not waker_pid(a.id):
            log(a.id, f"due: restarted missing waker (pid {ensure_waker(a.id)})")
        sys.exit(1)
    if time.time() - (st.get("revive_requested_at") or 0) < 2 * FULL_CHECK_S:
        sys.exit(1)  # a revival is already starting
    update(a.id, lambda s: s.update(revive_requested_at=time.time()))
    print(f"{a.id}: orchestrator terminal is gone while work remains; reviving from saved state")
    sys.exit(0)


def cmd_resume(a):
    st = load(a.id)
    md = paths(a.id)["md"]
    print(md.read_text() if md.exists() else "(no state file)")
    print("== woke for: " + "; ".join(st.get("last_wake") or ["(no recorded wake)"]))
    status = {w.get("dispatchId"): w.get("dispatchStatus") for w in observe(st)["workers"]}
    print("== assignments (latest 12):")
    for x in st.get("assignments", [])[-12:]:
        print(f"  {x.get('dispatch_id')} {status.get(x.get('dispatch_id'), '?'):10} {x.get('tier'):11} "
              f"{x.get('sub') or ''} {x.get('title') or ''}")
    mail = [m for m in peek_mail(st, 0)[1] if m.get("type") not in HOUSEKEEPING]
    print(f"== unread mail needing you: {len(mail)}. Process the whole batch with `orca orchestration check "
          "--json`, then ack it with --ack <deliveryId>.")


def send_signal(oid, lines):
    p = paths(oid)["wake"]
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "a") as f:
        f.writelines(s.replace("\n", " ") + "\n" for s in lines)


def cmd_signal(a):
    send_signal(a.id, [" ".join(a.reason)])
    print(f"signalled {a.id}")


def cmd_done(a):
    load(a.id)
    update(a.id, lambda s: s.update(status="done", armed=False))
    print(f"{a.id} marked done; its waker exits within {TICK_S}s")


def cmd_pause(a):
    load(a.id)
    update(a.id, lambda s: s.update(status="paused", armed_before_pause=bool(s.get("armed")), armed=False))
    print(f"{a.id} paused; its waker exits within {TICK_S}s. Resume: orch.py unpause {a.id}")


def cmd_unpause(a):
    st = load(a.id)
    if st.get("status") != "paused":
        die(f"{a.id} is {st.get('status')}, not paused")
    update(a.id, lambda s: s.update(status="active", stall={}, armed=bool(s.pop("armed_before_pause", False))))
    print(f"{a.id} active again; waker pid {ensure_waker(a.id)}. Its 20-minute check nudges interrupted workers.")


def cmd_status(a):
    for p in sorted((RT / "state").glob("*.json")):
        s = read_json(p) or {}
        oid = s.get("id", p.stem)
        woken = stamp(s["woken_at"]) if s.get("woken_at") else "-"
        print(f"{oid:14} {s.get('role', '?'):4} {s.get('status', '?'):6} armed={'yes' if s.get('armed') else 'no ':3} "
              f"waker={waker_pid(oid) or '-'} last_wake={woken} assignments={len(s.get('assignments', []))}")


def cmd_tiers(a):
    for name, t in json.loads((HERE / "tiers.json").read_text())["tiers"].items():
        print(f"{name:12} {'/'.join(t['roles']):6} {t['agent']:8} {t.get('model', '(opencode.json)'):15} "
              f"{t.get('effort', '-'):6} {'DISABLED ' if t.get('disabled') else ''}{t['use']}")


def main(argv=None):
    ap = argparse.ArgumentParser(prog="orch.py", description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("register", help="register this Orca terminal as orchestrator <id>; starts its waker")
    p.add_argument("id")
    p.add_argument("--role", choices=["main", "sub"], required=True)
    p.add_argument("--parent")
    p.add_argument("--task", help="sub-orchestrators: own Task ID from the preamble")
    p.add_argument("--dispatch", help="sub-orchestrators: own Dispatch ID from the preamble")
    p.add_argument("--objective")
    p = sub.add_parser("dispatch", help="start a supervised worker (or --sub orchestrator) on a tier")
    p.add_argument("id", help="the dispatching orchestrator")
    p.add_argument("--tier", required=True)
    p.add_argument("--sub", metavar="SUB_ID", help="dispatch a sub-orchestrator with this id")
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--spec")
    g.add_argument("--spec-file")
    g.add_argument("--task", help="existing Task ID (with --retry-of for a retry)")
    p.add_argument("--retry-of")
    p.add_argument("--title")
    for name, text in [("idle", "check saved state, arm the waker; then end your turn"),
                       ("waker", "internal: the wake-up loop started by register/idle"),
                       ("due", "Orca automation precheck: exit 0 only if <id> must be revived"),
                       ("resume", "print what is needed to continue after a wake"),
                       ("done", "mark <id> finished; its waker exits"),
                       ("pause", "stop <id>'s waker for now (no wakes, no nudges)"),
                       ("unpause", "make a paused <id> active again and restart its waker")]:
        sub.add_parser(name, help=text).add_argument("id")
    p = sub.add_parser("signal", help="wake <id> at its next tick (scripts, long jobs, other orchestrators)")
    p.add_argument("id")
    p.add_argument("reason", nargs="+")
    sub.add_parser("status", help="list orchestrators")
    sub.add_parser("tiers", help="list model tiers")
    a = ap.parse_args(argv)
    globals()["cmd_" + a.cmd](a)


if __name__ == "__main__":
    main()
