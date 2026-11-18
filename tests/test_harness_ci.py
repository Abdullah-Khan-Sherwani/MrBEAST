"""mock_ci tests a snapshot of the branch tip, logs one STATUS line per run and signals once per failing sha."""

import shlex
import subprocess
import sys
import time
from argparse import Namespace

import mock_ci
import pytest

MAKEFILE = """check:
\\ttest ! -f BROKEN
\\ttest -z "$$NIM_PROXY_API_KEY"
mock:
\\t@echo "mock PASS seed=$(SEED) job=stub"
\\ttest ! -f BROKEN_MOCK
mock-b:
\t@echo "phase-b PASS seed=$(SEED)"
\ttest ! -f BROKEN_MOCKB
"""


def git(repo, *args):
    return subprocess.run(
        ["git", "-C", str(repo), *args], check=True, capture_output=True, text=True
    ).stdout.strip()


def commit(repo, name=None, content="x"):
    if name:
        (repo / name).write_text(content)
    git(repo, "add", "-A")
    git(
        repo,
        "-c",
        "user.name=t",
        "-c",
        "user.email=t@t",
        "commit",
        "-q",
        "--allow-empty",
        "-m",
        "c",
    )
    return git(repo, "rev-parse", "HEAD")


@pytest.fixture
def ci(tmp_path, monkeypatch):
    monkeypatch.setenv(
        "NIM_PROXY_API_KEY", "real-looking-key"
    )  # must be scrubbed from CI runs
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "feat")
    (repo / "Makefile").write_text(MAKEFILE.replace("\\t", "\t"))
    commit(repo)
    spaced = tmp_path / "with space"  # the real project path has a space
    spaced.mkdir()
    recorder = spaced / "rec.sh"
    recorder.write_text(f'echo "$@" >> "{tmp_path}/signals"\n')
    args = Namespace(repo=str(repo), branch="feat", reports=tmp_path / "reports", interval=1200, poll=1, force=False,
                     signal_cmd=shlex.join(["sh", str(recorder)]))  # fmt: skip
    args.signals = lambda: (
        (tmp_path / "signals").read_text().splitlines()
        if (tmp_path / "signals").exists()
        else []
    )
    args.status = lambda: (args.reports / "STATUS.md").read_text().splitlines()[4:]
    args.repo_path = repo
    return args


def test_passing_commit_logs_all_seeds_and_signals_nothing(ci):
    state = {}
    assert mock_ci.step(ci, state)
    (line,) = ci.status()
    assert (
        "check=PASS" in line
        and "mock=PASS" in line
        and "repeat=5/5" in line
        and "job=stub" in line
    )
    assert "why=commit" in line and ci.signals() == []
    assert not mock_ci.step(ci, state)  # same sha, not due


def test_periodic_run_after_the_interval_has_no_repeat_seeds(ci):
    state = {}
    mock_ci.step(ci, state)
    state["at"] -= 1201
    assert mock_ci.step(ci, state)
    assert "why=periodic" in ci.status()[-1] and "repeat" not in ci.status()[-1]


def test_failure_signals_the_owner_once_per_sha(ci):
    state = {}
    sha = commit(ci.repo_path, "BROKEN")
    mock_ci.step(ci, state)
    state["at"] -= 1201
    mock_ci.step(ci, state)
    assert ci.signals() == [f"harness mock-ci failed at {sha[:9]}: make check"]
    assert "check=FAIL" in ci.status()[0]
    (ci.repo_path / "BROKEN").unlink()
    commit(ci.repo_path, "BROKEN_MOCK")
    mock_ci.step(ci, state)
    assert "make mock SEED=" in ci.signals()[-1]
    assert len(ci.signals()) == 2


def test_owner_change_redirects_the_signal(ci):
    mock_ci.main(["owner", "main", "--reports", str(ci.reports)])
    commit(ci.repo_path, "BROKEN")
    mock_ci.step(ci, {})
    assert ci.signals()[0].startswith("main mock-ci failed")


def test_uncommitted_changes_are_not_tested(ci):
    (ci.repo_path / "BROKEN").write_text("work in progress")
    mock_ci.step(ci, {})
    assert "check=PASS" in ci.status()[0] and ci.signals() == []


def test_one_instance_only(ci):
    cmd = [sys.executable, mock_ci.__file__, "run", "--repo", ci.repo, "--branch", "feat", "--reports", str(ci.reports),
           "--signal-cmd", ci.signal_cmd, "--poll", "1"]  # fmt: skip
    first = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        while (
            not (ci.reports / "mock-ci.pid").exists()
            or not (ci.reports / "mock-ci.pid").read_text()
        ):
            time.sleep(0.1)
        second = subprocess.run(
            cmd, capture_output=True, text=True, timeout=30, check=False
        )
        assert (
            second.returncode != 0
            and "already running" in second.stderr + second.stdout
        )
        assert mock_ci.pid_of(ci.reports) == first.pid
    finally:
        first.terminate()
        first.wait(timeout=10)
    assert mock_ci.pid_of(ci.reports) is None


def once_args(ci):
    return [
        "once",
        "--repo",
        ci.repo,
        "--branch",
        "feat",
        "--reports",
        str(ci.reports),
        "--signal-cmd",
        ci.signal_cmd,
    ]


def test_once_signals_a_failing_sha_only_the_first_time(ci):
    commit(ci.repo_path, "BROKEN")
    mock_ci.main(once_args(ci))
    mock_ci.main(once_args(ci))
    assert len(ci.signals()) == 1 and len(ci.status()) == 2


def test_a_make_killed_by_a_signal_is_retried_once(ci):
    marker = ci.repo_path / "marker"
    makefile = "check:\n\t@if [ ! -f {m} ]; then touch {m}; kill -TERM $$$$; fi\nmock:\n\t@echo mock PASS job=stub\nmock-b:\n\t@echo ok\n"
    (ci.repo_path / "Makefile").write_text(makefile.format(m=marker.name))
    commit(ci.repo_path)
    mock_ci.step(ci, {})
    assert "check=PASS" in ci.status()[0] and ci.signals() == []


def test_phase_b_failure_is_reported_with_its_own_name(ci):
    sha = commit(ci.repo_path, "BROKEN_MOCKB")
    mock_ci.step(ci, {})
    assert ci.signals() == [
        f"harness mock-ci failed at {sha[:9]}: make mock-b SEED="
        + ci.signals()[0].rsplit("=", 1)[1]
    ]
