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
    stub_env(latency=0.2)
    result = run(tmp_path, "--max-minutes", "0.004")
    assert result["capped"] == "max_minutes"
    assert 0 < result["calls"] < 20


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
