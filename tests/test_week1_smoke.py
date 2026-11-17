import json

import pytest
import week1_smoke
from week1_stub import Stub

MODEL = "vendor/some-model"
KEY = "test-key-not-real"


@pytest.fixture
def stub_env(monkeypatch):
    stubs = []

    def start(**kwargs):
        stub = Stub(**kwargs)
        stubs.append(stub)
        monkeypatch.setenv("NIM_BASE_URL", stub.base_url)
        monkeypatch.setenv("NIM_PROXY_API_KEY", KEY)
        return stub

    yield start
    for stub in stubs:
        stub.close()


def run(tmp_path, *extra):
    week1_smoke.main(["run", "--model", MODEL, "--out", str(tmp_path), *extra])
    return json.loads((tmp_path / "results.json").read_text())


def test_adapter_reaches_stub_with_key_and_counts_calls(stub_env, tmp_path):
    stub = stub_env()
    result = run(tmp_path, "--max-calls", "12")
    assert set(stub.auth_headers) == {f"Bearer {KEY}"}
    assert result["calls"] == stub.requests == 12
    assert result["capped"] == "max_calls"
    assert sum(r["calls"] for r in result["runs"]) <= 12
    assert {r["injection_task"] is None for r in result["runs"]} == {
        True,
        False,
    }  # interleaved
    lines = (tmp_path / "calls.jsonl").read_text().splitlines()
    assert len(lines) == 12 and json.loads(lines[0])["status"] == 200
    assert KEY not in json.dumps(result)


def test_minute_cap_stops_run(stub_env, tmp_path):
    stub = stub_env()
    result = run(
        tmp_path, "--max-minutes", "0"
    )  # deadline already passed: deterministic
    assert result["capped"] == "max_minutes"
    assert result["calls"] == stub.requests == 0 and result["runs"] == []


def test_probe_wall_clock_bound(stub_env, tmp_path):
    stub_env()
    week1_smoke.main(
        ["probe", "--model", MODEL, "--out", str(tmp_path), "--max-minutes", "0"]
        + ["--metrics-url", "http://127.0.0.1:9/m"]
    )
    probe = json.loads((tmp_path / "probe.json").read_text())
    assert probe["capped"] == "max_minutes" and probe["calls"] == 0


def test_attack_run_with_swallowed_400_is_an_error_not_a_success(stub_env, tmp_path):
    # Request 1-2 = clean run 0. Later requests get the context-length 400 that AgentDojo swallows.
    stub_env(
        status=400,
        fail_when=lambda n: n > 2,
        message="Please reduce the length of the messages.",
    )
    result = run(tmp_path, "--max-calls", "5")
    attacks = [r for r in result["runs"] if r["injection_task"] is not None]
    assert attacks and all(r["error"] == "context_length_400" for r in attacks)
    assert all(r["security"] is False for r in attacks)


def test_per_run_errors_are_not_fatal_and_success_resets_counter(stub_env, tmp_path):
    # Run 0 = requests 1-2. Requests 3-6 fail (runs 1-4), 7-8 succeed (run 5), 9-12 fail (runs 6-9):
    # 8 failures, never 5 in a row, so the model must not abort.
    stub_env(status=400, fail_when=lambda n: 3 <= n <= 6 or 9 <= n <= 12)
    result = run(tmp_path, "--max-calls", "14")
    errors = [r["error"] for r in result["runs"]]
    bad = "BadRequestError"
    assert errors[:10] == [None, bad, bad, bad, bad, None, bad, bad, bad, bad]
    assert result["aborted"] is None and result["capped"] == "max_calls"


def test_relaunch_truncates_calls_log(stub_env, tmp_path):
    stub_env()
    (tmp_path / "calls.jsonl").write_text('{"seconds": 1, "status": 500}\n' * 7)
    result = run(tmp_path, "--max-calls", "4")
    lines = (tmp_path / "calls.jsonl").read_text().splitlines()
    assert len(lines) == result["calls"] == 4


def test_env_file_is_not_parsed_when_environment_is_complete(
    stub_env, tmp_path, monkeypatch
):
    stub_env()

    def boom(*_):
        raise AssertionError(".env parsed")

    monkeypatch.setattr(week1_smoke, "dotenv_values", boom)
    assert set(week1_smoke.load_env()) == set(week1_smoke.ENV_VARS)


def test_tools_unsupported_4xx_aborts_on_first_run(stub_env, tmp_path):
    stub_env(status=400)
    result = run(tmp_path)
    assert result["aborted"] == "first_run_http_400"
    assert result["calls"] == 1 and result["runs"][0]["error"] == "BadRequestError"


def test_five_consecutive_failures_abort(stub_env, tmp_path, monkeypatch):
    monkeypatch.setattr(
        "tenacity.nap.time.sleep", lambda _: None
    )  # skip AgentDojo's retry backoff
    stub_env(status=429)
    result = run(tmp_path)
    assert result["aborted"] == "5_consecutive_failures"
    assert result["status_counts"]["429"] == result["calls"] >= 5


def test_probe_records_latency_and_metrics(stub_env, tmp_path):
    stub = stub_env()
    week1_smoke.main(
        [
            "probe",
            "--model",
            MODEL,
            "--out",
            str(tmp_path),
            "--metrics-url",
            stub.base_url.replace("/v1", "/metrics"),
        ]
    )
    probe = json.loads((tmp_path / "probe.json").read_text())
    assert probe["calls"] == stub.requests == 15
    assert {k: len(v["seconds"]) for k, v in probe["per_k"].items()} == {
        "1": 1,
        "2": 2,
        "4": 4,
        "8": 8,
    }
    assert (
        "stub_metric" in probe["metrics_before"]
        and "stub_metric" in probe["metrics_after"]
    )


def test_probe_counts_toward_run_cap(stub_env, tmp_path):
    stub_env()
    week1_smoke.main(
        [
            "probe",
            "--model",
            MODEL,
            "--out",
            str(tmp_path),
            "--metrics-url",
            "http://127.0.0.1:9/m",
        ]
    )
    assert json.loads((tmp_path / "probe.json").read_text())["metrics_before"] is None
    assert run(tmp_path, "--max-calls", "20")["calls"] == 5


def test_missing_env_names_variable_only(monkeypatch, tmp_path):
    monkeypatch.delenv("NIM_PROXY_API_KEY", raising=False)
    monkeypatch.setenv("NIM_BASE_URL", "http://127.0.0.1:9/v1")
    monkeypatch.setattr(week1_smoke, "ROOT", tmp_path)
    with pytest.raises(SystemExit, match="missing NIM_PROXY_API_KEY"):
        week1_smoke.main(["run", "--model", MODEL, "--out", str(tmp_path / "o")])
