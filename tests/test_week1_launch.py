import os
import shutil
import signal
import subprocess
import time
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "scripts/week1_launch.sh"

UV_STUB = """#!/bin/sh
# Stub uv: model listing prints one id; the smoke steps sleep when STUB_HANG is set.
case "$*" in
*"python -c"*) echo vendor/model ;;
*week1_smoke.py*)
    touch "$STUBDIR/started"
    [ -z "$STUB_HANG" ] || exec sleep 30 ;;
esac
exit "${STUB_EXIT:-0}"
"""
PY_STUB = '#!/bin/sh\necho "$*" >>"$STUBDIR/signals"\n'


@pytest.fixture
def launcher(tmp_path):
    root = tmp_path / "sp ace"  # the path contains a space on purpose
    (root / "scripts").mkdir(parents=True)
    shutil.copy(SCRIPT, root / "scripts/week1_launch.sh")
    bindir = tmp_path / "bin"
    bindir.mkdir()
    for name, body in (("uv", UV_STUB), ("python3", PY_STUB)):
        (bindir / name).write_text(body)
        (bindir / name).chmod(0o755)

    def start(**env):
        e = {**os.environ, "PATH": f"{bindir}:{os.environ['PATH']}"}
        e |= {"WEEK1_DETACHED": "1", "STUBDIR": str(tmp_path)} | env
        return subprocess.Popen(
            ["/bin/sh", str(root / "scripts/week1_launch.sh")], env=e
        )

    return start, tmp_path


def signals(tmp_path):
    f = tmp_path / "signals"
    return f.read_text().splitlines() if f.exists() else []


def test_normal_exit_signals_once_with_real_code(launcher):
    start, tmp = launcher
    assert start(STUB_EXIT="3").wait(timeout=20) == 3
    assert [s.endswith("week1-smoke exited 3") for s in signals(tmp)] == [True]


def test_signal_target_defaults_to_main(launcher, monkeypatch):
    start, tmp = launcher
    monkeypatch.delenv("ORCH_SIGNAL_TARGET", raising=False)
    assert start(STUB_EXIT="0").wait(timeout=20) == 0
    assert [s.endswith("signal main week1-smoke exited 0") for s in signals(tmp)] == [
        True
    ]


def test_signal_target_from_env(launcher):
    start, tmp = launcher
    assert start(STUB_EXIT="0", ORCH_SIGNAL_TARGET="wk2-base").wait(timeout=20) == 0
    assert [
        s.endswith("signal wk2-base week1-smoke exited 0") for s in signals(tmp)
    ] == [True]


@pytest.mark.parametrize(("sig", "code"), [(signal.SIGTERM, 143), (signal.SIGINT, 130)])
def test_killed_job_signals_exactly_once(launcher, sig, code):
    start, tmp = launcher
    proc = start(STUB_HANG="1")
    deadline = time.monotonic() + 15
    while not (tmp / "started").exists():
        assert time.monotonic() < deadline, "stub step never started"
        time.sleep(0.05)
    proc.send_signal(sig)
    assert proc.wait(timeout=15) == code
    assert [s.endswith(f"week1-smoke exited {code}") for s in signals(tmp)] == [True]
