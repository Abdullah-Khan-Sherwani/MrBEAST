"""Mock CI: a detached local loop that runs `make check` and `make mock` on the branch tip. No real model.

  python3 scripts/mock_ci.py start | stop | status | owner <id> | once

The loop polls the branch; on a new commit, and at least every 20 minutes, it tests a `git archive` snapshot
of the tip (never the shared working tree) with `make check` and `make mock SEED=<fresh>`; a new commit adds
5 more seeds to catch flakiness. One line per run goes to reports/mock-ci/STATUS.md (raw logs: raw/, git-
ignored). The first failing check of a sha runs `orch.py signal <owner> "mock-ci failed at <sha>: <check>"`.
One instance: flock on the pid file. The owner (default `harness`) is read from reports/mock-ci/owner.
"""

import argparse
import fcntl
import json
import os
import re
import shlex
import signal
import subprocess
import sys
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REPEAT_SEEDS = 5
TIMEOUT_S = 1800
KILLED = {-1, -9, -15, 137, 143}  # timeout, SIGKILL, SIGTERM (also as a shell status)
KILL_TEXT = re.compile(
    r"\*\*\* \[[^\]]*\] (?:Terminated|Killed|Error (?:137|143))"
)  # make reports a killed recipe this way
SCRUB = re.compile(
    r"^(NIM_|OPENAI_|ANTHROPIC_)"
)  # no real model can be reached from a CI run


def tip(repo, branch):
    r = subprocess.run(
        ["git", "-C", repo, "rev-parse", f"refs/heads/{branch}"],
        check=False,
        capture_output=True,
        text=True,
    )
    return r.stdout.strip() or None


def snapshot(repo, sha, dest):
    archive = subprocess.Popen(
        ["git", "-C", repo, "archive", sha], stdout=subprocess.PIPE
    )
    subprocess.run(["tar", "-x", "-C", dest], stdin=archive.stdout, check=True)
    archive.wait()


def ci_env(snap):
    env = {k: v for k, v in os.environ.items() if not SCRUB.match(k)}
    return env | {
        "UV_PROJECT_ENVIRONMENT": str(
            ROOT / ".venv"
        ),  # reuse the venv, never rebuild it
        "UV_NO_SYNC": "1",
        "PYTHONPATH": os.pathsep.join(
            [str(snap), str(Path(snap) / "scripts")]
        ),  # the snapshot, not the live tree
    }


def make(snap, target, log, extra=()):
    """-> (ok, output). Full output goes to the raw log. A make killed by a signal (an overloaded or
    cleaned-up machine, not a code failure) is run once more before it counts as a failure."""
    cmd = ["make", "-C", str(snap), target, *extra]
    for attempt in (1, 2):
        try:
            r = subprocess.run(
                cmd,
                check=False,
                env=ci_env(snap),
                capture_output=True,
                text=True,
                timeout=TIMEOUT_S,
            )
            code, out = r.returncode, r.stdout + r.stderr
        except subprocess.TimeoutExpired:
            code, out = -1, f"timeout after {TIMEOUT_S}s"
        if code == 0 or not (code in KILLED or KILL_TEXT.search(out)):
            break
        log.parent.mkdir(parents=True, exist_ok=True)
        log.with_suffix(f".killed{attempt}").write_text(out)
    log.parent.mkdir(parents=True, exist_ok=True)
    log.write_text(out)
    return code == 0, out


def run_pass(repo, sha, new_commit, reports, seed0):
    """-> (failed check name or None, status line fields)."""
    raw, failed, job, started = reports / "raw", None, "?", time.monotonic()
    fields = {"sha": sha[:9], "why": "commit" if new_commit else "periodic"}
    with tempfile.TemporaryDirectory(prefix="mock-ci-") as snap:
        snapshot(repo, sha, snap)
        stamp = f"{int(time.time())}-{sha[:7]}"
        ok, _ = make(snap, "check", raw / f"{stamp}-check.log")
        fields["check"] = "PASS" if ok else "FAIL"
        failed = None if ok else "make check"
        seeds = [seed0] + (
            [seed0 + i for i in range(1, REPEAT_SEEDS + 1)] if new_commit else []
        )
        results, phase_b = [], []
        for seed in seeds:
            ok_mock, out = make(
                snap, "mock", raw / f"{stamp}-mock-{seed}.log", [f"SEED={seed}"]
            )
            ok_b, _ = make(
                snap, "mock-b", raw / f"{stamp}-mock-b-{seed}.log", [f"SEED={seed}"]
            )
            results.append(ok_mock and ok_b)
            phase_b.append(ok_b)
            job = (re.search(r"job=(\w+)", out) or [None, job])[1]
            for target, good in (("mock", ok_mock), ("mock-b", ok_b)):
                if not good and failed is None:
                    failed = f"make {target} SEED={seed}"
        fields["mock"] = (
            f"{'PASS' if results[0] and phase_b[0] else 'FAIL'} seed={seed0} (mock + mock-b)"
        )
        if new_commit:
            fields["repeat"] = f"{sum(results[1:])}/{REPEAT_SEEDS}"
    fields |= {"job": job, "seconds": int(time.monotonic() - started)}
    return failed, fields


def append_status(reports, fields):
    path = reports / "STATUS.md"
    if not path.exists():
        path.write_text(
            "# mock-ci status\n\nOne line per run (UTC). Raw logs: `raw/` (git-ignored).\n\n"
        )
    stamp = datetime.now(UTC).strftime("%Y-%m-%d %H:%M:%S")
    with path.open("a") as f:
        f.write(f"- {stamp} " + " ".join(f"{k}={v}" for k, v in fields.items()) + "\n")


def owner(reports):
    file = reports / "owner"
    return file.read_text().strip() if file.exists() else "harness"


def step(a, state):
    """One pass if due. `state` = {sha, at, signalled}; -> True if a pass ran."""
    sha = tip(a.repo, a.branch)
    new = sha != state.get("sha")
    if not sha or not (
        new or a.force or time.time() - state.get("at", 0) >= a.interval
    ):
        return False
    failed, fields = run_pass(a.repo, sha, new, a.reports, int(time.time()) % 100000)
    append_status(a.reports, fields)
    if failed and sha not in state.setdefault("signalled", []):
        state["signalled"].append(sha)
        subprocess.run(
            [
                *shlex.split(a.signal_cmd),
                owner(a.reports),
                f"mock-ci failed at {sha[:9]}: {failed}",
            ],
            check=False,
            cwd=ROOT,
        )
    state |= {"sha": sha, "at": time.time()}
    return True


def load_state(reports):
    file = reports / "raw" / "state.json"
    return json.loads(file.read_text()) if file.exists() else {}


def save_state(reports, state):
    (reports / "raw").mkdir(parents=True, exist_ok=True)
    (reports / "raw" / "state.json").write_text(json.dumps(state))


def loop(a):
    a.reports.mkdir(parents=True, exist_ok=True)
    lock = open(a.reports / "mock-ci.pid", "a+")  # noqa: SIM115  kept open: it holds the flock; not "w", which would wipe the live pid
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        sys.exit("mock-ci already running")
    lock.seek(0)
    lock.truncate()
    lock.write(str(os.getpid()))
    lock.flush()
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    state = load_state(a.reports)
    while True:
        if step(a, state):
            save_state(a.reports, state)
        time.sleep(a.poll)


def pid_of(reports):
    """Pid of the running loop, or None (the lock is the truth, the pid file only names it)."""
    file = reports / "mock-ci.pid"
    if not file.exists():
        return None
    with file.open() as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return int(f.read() or 0) or None
    return None


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("cmd", choices=("start", "stop", "status", "owner", "once", "run"))
    ap.add_argument("name", nargs="?", help="new owner id for `owner`")
    ap.add_argument("--repo", default=str(ROOT))
    ap.add_argument("--branch", default="agents/memoryguard")
    ap.add_argument("--reports", type=Path, default=ROOT / "reports" / "mock-ci")
    ap.add_argument(
        "--interval",
        type=int,
        default=1200,
        help="seconds between runs without a new commit",
    )
    ap.add_argument("--poll", type=int, default=30)
    ap.add_argument(
        "--signal-cmd",
        default=shlex.join(["python3", str(ROOT / "orchestra" / "orch.py"), "signal"]),
    )
    a = ap.parse_args(argv)
    a.reports.mkdir(parents=True, exist_ok=True)
    a.force = a.cmd == "once"
    pid = pid_of(a.reports)
    if a.cmd == "run":
        loop(a)
    elif a.cmd == "once":
        state = load_state(a.reports)
        print("ran" if step(a, state) else "no branch tip")
        save_state(a.reports, state)
    elif a.cmd == "owner":
        (a.reports / "owner").write_text(a.name + "\n")
        print(f"owner: {a.name}")
    elif a.cmd == "start":
        if pid:
            sys.exit(f"mock-ci already running (pid {pid})")
        cmd = [sys.executable, __file__, "run", *sys.argv[2:]]
        with open(a.reports / "mock-ci.log", "a") as log:
            subprocess.Popen(
                cmd, stdout=log, stderr=log, start_new_session=True, cwd=ROOT
            )
        print("mock-ci started; `scripts/mock_ci.py status` to check")
    elif a.cmd == "stop":
        if pid:
            os.kill(pid, signal.SIGTERM)
        print(f"stopped pid {pid}" if pid else "not running")
    else:
        status = a.reports / "STATUS.md"
        lines = status.read_text().splitlines()[-5:] if status.exists() else []
        print(
            f"{'running pid ' + str(pid) if pid else 'not running'}; owner {owner(a.reports)}"
        )
        print("\n".join(lines))


if __name__ == "__main__":
    main()
