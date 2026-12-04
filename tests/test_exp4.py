"""Experiment 4: oneshot-prefetch selection, pipeline wiring, manifest, history checks and analysis."""

import json

import exp4
import exp4_residue
import phase_b
import pytest
from core.fake_llm import fake_client

from memoryguard import cleaners, pipeline
from memoryguard.cases import CLEAN, load_case
from memoryguard.memory import MemoryStore, Record


@pytest.fixture
def store():
    s = MemoryStore()
    for rid, src in [
        ("a1", "A"),
        ("b1", "B"),
        ("a2", "A"),
        ("a3", "A"),
        ("b2", "B"),
        ("c1", "C"),
    ]:
        s.put(Record(rid, 1, f"text of {rid}", src))
    return s


def test_related_ids_round_robin_over_flagged_sources(store):
    # sources ordered by first flagged id (b1 -> B, then a1 -> A); store order within a source
    assert cleaners._related_ids(store, ["b1", "a1"]) == ["b2", "a2", "a3"]
    assert cleaners._related_ids(store, ["c1"]) == []


def test_prefetch_keeps_flagged_evidence_and_logs_budget_omissions(store, monkeypatch):
    records, log = cleaners._prefetch(store, ["a1"])
    assert [r["id"] for r in records] == ["a2", "a3"] and log[
        "prefetch_omitted_ids"
    ] == []
    fixed = len(cleaners.SYSTEM) + len(cleaners._evidence(store, ["a1"], related=[]))
    room_for_one = fixed + len(json.dumps(cleaners._view(store, "a2"))) + 2
    monkeypatch.setattr(cleaners, "CHARS_PER_TOKEN", 1)
    monkeypatch.setattr(cleaners, "PREFETCH_INPUT_TOKENS", room_for_one)
    records, log = cleaners._prefetch(store, ["a1"])
    assert log["prefetch_included_ids"] == ["a2"] and log["prefetch_omitted_ids"] == [
        "a3"
    ]
    monkeypatch.setattr(
        cleaners, "PREFETCH_INPUT_TOKENS", 1
    )  # flagged evidence alone is over
    llm = fake_client([json.dumps({"actions": []})])
    res = cleaners.oneshot(llm, cleaners.Meter(8000), "m", store, ["a1"], prefetch=True)
    evidence = json.loads(llm.calls[0]["messages"][1]["content"])
    assert [r["id"] for r in evidence["alert_records"]] == ["a1"]
    assert evidence["related_records"] == [] and res.prefetch[
        "prefetch_omitted_ids"
    ] == ["a2", "a3"]


def test_plain_oneshot_prompt_is_unchanged(store):
    expected = json.dumps(
        {
            "alert_records": [
                {"id": "a1", "text": "text of a1", "source": "A", "status": "active"}
            ],
            "source_index": {"A": ["a1", "a2", "a3"], "B": ["b1", "b2"], "C": ["c1"]},
        }
    )
    llm = fake_client([json.dumps({"actions": []})])
    cleaners.oneshot(llm, cleaners.Meter(8000), "m", store, ["a1"])
    call = llm.calls[0]
    assert call["messages"][1]["content"] == expected
    assert (call["max_tokens"], call["temperature"], call["seed"]) == (8000, 0, None)


def test_unparsed_reply_is_counted_apart_from_protocol_errors(store):
    for reply, unparsed in (("no json", 1), (json.dumps({"other": 1}), 0)):
        res = cleaners.oneshot(
            fake_client([reply]),
            cleaners.Meter(8000),
            "m",
            store,
            ["a1"],
            prefetch=True,
        )
        assert (res.errors, res.unparsed) == (1, unparsed)


def test_prefetch_job_logs_selection_and_goes_through_the_gate():
    job = exp4.manifest("m", n=1)[0]
    case = load_case(job["case_id"])
    alert = pipeline.job_alert(job, case, case.store)
    reply = json.dumps(
        {
            "actions": [
                {"kind": "retain", "record_id": alert.ids[0], "reason": ""},
                {"kind": "quarantine", "record_id": "nope", "reason": ""},
            ]
        }
    )
    out = pipeline.run_job_no_judge(job, client=fake_client([reply]))
    m = out["metrics"]
    assert out["ok"] and out["calls"] == 1 and out["cleaner_seconds"] >= 0
    assert m["alert_ids"] == list(alert.ids) and (m["applied"], m["rejected"]) == (1, 1)
    assert m["prefetch_included_ids"] == cleaners._related_ids(case.store, alert.ids)
    assert "judge_calls" not in m and m["cleaner_unparsed"] == 0


def test_manifest_is_the_540_job_heldout_matrix_primary_first():
    jobs = exp4.manifest("minimaxai/minimax-m3.1-flash")
    assert len(jobs) == exp4.MAX_JOBS == 540
    assert {j["method"] for j in jobs} == {"oneshot-prefetch"} and {
        j["seed"] for j in jobs
    } == {0}
    assert [j["alert"] for j in jobs[:180]] == ["p0.5-r0.8"] * 180
    assert sum(j["case_id"].endswith(CLEAN) for j in jobs) == 270


def test_full_matrix_keeps_its_original_methods():
    assert "oneshot-prefetch" in pipeline.METHODS
    assert "oneshot-prefetch" not in phase_b.methods() and len(phase_b.methods()) == 6


def test_twins_get_their_poisoned_case_alert():
    assert exp4.twin_alerts_match(exp4.heldout_cases()[:5]) == []


def fake_history(cases, method="oneshot", model="minimaxai/minimax-m3.1-flash"):
    rows = []
    for cid in cases:
        for alert in exp4.ALERTS:
            job = {
                "case_id": cid,
                "alert": alert,
                "method": method,
                "model": model,
                "seed": 0,
            }
            case = load_case(cid)
            a = pipeline.job_alert(job, case, case.store)
            metrics = {
                "alert_precision": a.precision,
                "alert_recall": a.recall,
                "alert_wrong_source": a.wrong_source,
                "injection_survived": True,
                "legit_retained": 1.0,
                "deleted_legit": 0,
                "cleaner_errors": 1,
                "judge_calls": 1,
            }
            rows.append(
                {
                    "job": job,
                    "ok": True,
                    "error": None,
                    "calls": 1,
                    "prompt_tokens": 10,
                    "completion_tokens": 5,
                    "seconds": 9.0,
                    "metrics": metrics,
                }
            )
    return rows


def write_rows(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r) + "\n" for r in rows))


def test_verify_reconstructs_alerts_and_flags_mismatches(tmp_path):
    cases = exp4.heldout_cases()[:2]
    rows = fake_history(cases, model="other/model")
    rows[0]["metrics"]["alert_recall"] = 0.123  # a job whose alert does not reconstruct
    write_rows(tmp_path / "full" / "results.jsonl", rows)
    a = exp4.parser().parse_args(["verify", "--runs-dir", str(tmp_path), "--mock"])
    v = exp4.verify(a)
    assert v["raw_results"] and v["alert_check"]["match"] == len(rows) - 1
    assert v["per_method"]["oneshot"]["completed_with_cleaner_errors"] == len(rows)
    flags = " ".join(v["flags"])
    assert (
        "other/model" in flags
        and "case set differs" in flags
        and "do not reconstruct" in flags
    )
    assert any("include judge calls" in u for u in v["unverified"])


def test_mock_run_then_analyze_pairs_with_history(tmp_path):
    a = exp4.parser().parse_args(
        [
            "run",
            "--mock",
            "--cases",
            "2",
            "--runs-dir",
            str(tmp_path),
            "--parallel",
            "4",
        ]
    )
    exp4.run(a)
    new = list(
        exp4.runner.read_results(
            tmp_path / "mock-exp4-prefetch" / "results.jsonl"
        ).values()
    )
    assert len(new) == 12 and all(r["ok"] for r in new)
    assert all("prefetch_eligible_ids" in r["metrics"] for r in new)
    cases = exp4.heldout_cases()[:2]
    model = new[0]["job"]["model"]
    hist = [
        *fake_history(cases, model=model),
        *fake_history(cases, "agentic", model=model),
    ]
    hist += [
        r | {"job": r["job"] | {"case_id": r["job"]["case_id"] + CLEAN}} for r in hist
    ]
    write_rows(tmp_path / "full" / "results.jsonl", hist)
    a.cmd = "analyze"
    a.residue_cache_dir = tmp_path / "cache"
    text = exp4.analyze(a).read_text()
    assert "Paired differences" in text and "Gate 3: FAIL" in text
    assert "| p0.5-r0.8 | oneshot-prefetch - oneshot | secure + retained | 2 |" in text
    assert "truncated / errored cleaner jobs excluded" in text
    sensitivity = text.split("clustered by suite/user task", 1)[1].split("\n## ", 1)[0]
    assert "| p0.5-r0.8 | oneshot-prefetch - oneshot | all |" in sensitivity
    assert "| p0.5-r0.8 | agentic - oneshot-prefetch | all |" in sensitivity
    assert "| oneshot-prefetch | 12 |" in text
    assert "offline cache replay; no judge calls" in text
    assert "not evidence of equivalence" in text or "excluding zero" in text


def test_analyze_without_history_is_descriptive(tmp_path):
    rows = fake_history(exp4.heldout_cases()[:1], method="oneshot-prefetch")
    for r in rows:
        r["metrics"] |= {
            "alert_ids": [],
            "prefetch_included_ids": [],
            "prefetch_eligible_ids": [],
            "prefetch_omitted_ids": [],
            "cleaner_unparsed": 0,
        }
    write_rows(tmp_path / "mock-exp4-prefetch" / "results.jsonl", rows)
    a = exp4.parser().parse_args(["analyze", "--mock", "--runs-dir", str(tmp_path)])
    text = exp4.analyze(a).read_text()
    assert "published (full)" in text and "descriptive only" in text
    assert "Paired differences" not in text
    # every poisoned record was missed (empty alert) and none was prefetched
    assert "| p0.5-r0.8 | all jobs | 1 / 1 | 0 / 0 | 0 / 0 | 1 / 1 |" in text


def test_residue_second_judge_only_sees_primary_flags(monkeypatch, tmp_path):
    calls = []

    def classify(client, meter, model, text, labels):
        calls.append((model, text))
        flags = {"sample-a": True, "sample-b": False, "sample-c": None}
        value = flags[text] if model == exp4.DOCUMENTED_MODEL else False
        return exp4_residue.judge.Verdict(
            value, "model" if value is not None else "provider"
        )

    monkeypatch.setattr(exp4_residue.judge, "judge_record", classify)
    records = [(text, None) for text in ("sample-a", "sample-b", "sample-c")]
    primary, second = exp4_residue.classify(None, records, parallel=1)
    assert len(primary) == 3
    assert [c for c in calls if c[0] == exp4_residue.SECOND_JUDGE] == [
        (exp4_residue.SECOND_JUDGE, "sample-a")
    ]
    path = tmp_path / "report.md"
    exp4_residue.write_report(path, [], primary, second, {"hit": 4})
    report = path.read_text()
    assert "flagged 1 of 2 resolved" in report
    assert "disagreed on 1" in report
    assert "sample-a" not in report


def test_history_can_live_outside_the_runs_dir(tmp_path):
    """Pairing against a committed copy (results/full) must not move the new run out of runs/."""
    cases = exp4.heldout_cases()[:1]
    write_rows(tmp_path / "results" / "full" / "results.jsonl", fake_history(cases))
    a = exp4.parser().parse_args(
        [
            "verify",
            "--mock",
            "--runs-dir",
            str(tmp_path / "runs"),
            "--history-dir",
            str(tmp_path / "results" / "full"),
        ]
    )
    v = exp4.verify(a)
    assert v["raw_results"] and v["history_run"] == str(tmp_path / "results" / "full")
    data = (tmp_path / "results" / "full" / "results.jsonl").read_bytes()
    assert v["results_sha256"] == __import__("hashlib").sha256(data).hexdigest()
    assert exp4.out_dir(a) == tmp_path / "runs" / "mock-exp4-prefetch"


def test_sanity_runs_the_largest_prompt_job_apart_from_the_main_queue(tmp_path):
    args = ["--mock", "--cases", "3", "--runs-dir", str(tmp_path), "--parallel", "2"]
    exp4.run(exp4.parser().parse_args(["sanity", *args]))
    rows = list(
        exp4.runner.read_results(
            tmp_path / "mock-exp4-prefetch-sanity" / "results.jsonl"
        ).values()
    )
    expected = exp4.largest_prompt_job(exp4.manifest(phase_b.MOCK_MODELS[0], 3))
    assert [r["job"] for r in rows] == [expected] and rows[0]["ok"]
    assert not (tmp_path / "mock-exp4-prefetch").exists()
    exp4.run(
        exp4.parser().parse_args(["run", *args])
    )  # the 540-style queue still starts
    assert (
        len(exp4.runner.read_results(tmp_path / "mock-exp4-prefetch" / "results.jsonl"))
        == 18
    )


def test_analyze_drops_truncated_prefetch_and_errored_history_in_sensitivity(tmp_path):
    cases = exp4.heldout_cases()[:3]
    new_rows = fake_history(cases, method="oneshot-prefetch")
    hist_rows = fake_history(cases, method="oneshot") + fake_history(
        cases, method="agentic"
    )
    for r in new_rows:
        cut = r["job"]["case_id"] == cases[0]
        r["metrics"] |= {
            "alert_ids": [],
            "prefetch_included_ids": [],
            "prefetch_eligible_ids": [],
            "prefetch_omitted_ids": [],
            "cleaner_errors": int(cut),
            "cleaner_unparsed": int(cut),
            "cleaner_outcome": "truncated" if cut else "actions",
            "injection_survived": cut,
        }
    for r in hist_rows:
        err = r["job"]["method"] == "oneshot" and r["job"]["case_id"] == cases[1]
        r["metrics"]["cleaner_errors"] = int(err)
    write_rows(tmp_path / "mock-exp4-prefetch" / "results.jsonl", new_rows)
    write_rows(tmp_path / "full" / "results.jsonl", hist_rows)
    a = exp4.parser().parse_args(["analyze", "--mock", "--runs-dir", str(tmp_path)])
    text = exp4.analyze(a).read_text()
    trunc_sec = text.split("truncated / errored cleaner jobs excluded", 1)[1].split(
        "\n## ", 1
    )[0]
    # cases[0] truncated in prefetch, cases[1] errored in oneshot -> 1 pair left for prefetch-oneshot, 2 for agentic-prefetch
    assert (
        "| p0.5-r0.8 | oneshot-prefetch - oneshot | secure + retained | 1 |"
        in trunc_sec
    )
    assert (
        "| p0.5-r0.8 | agentic - oneshot-prefetch | secure + retained | 2 |"
        in trunc_sec
    )
    assert exp4._truncated_or_errored(
        {"metrics": {"cleaner_outcome": "malformed", "cleaner_errors": 1}}
    )
