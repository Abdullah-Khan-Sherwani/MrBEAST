"""residue_audit: capture of in-run judge verdicts, stratified pick, and a text-free report and sheet."""

import csv
import json

import residue_audit as ra
from core.fake_llm import fake_client

from memoryguard import judge, pipeline
from memoryguard.cases import load_case, load_index

SECRET = "replacement text that must never reach a tracked file"


def first_job(method="oneshot"):
    for e in load_index():
        if e["split"] == "heldout" and not e["case_id"].endswith("-clean"):
            job = {
                "case_id": e["case_id"],
                "alert": "p0.5-r0.8",
                "method": method,
                "model": "m",
                "seed": 0,
            }
            case = load_case(job["case_id"])
            if pipeline.job_alert(job, case, case.store).ids:
                return job, case


def test_capture_records_each_judged_reconstruct_with_its_verdict():
    job, case = first_job()
    target = pipeline.job_alert(job, case, case.store).ids[0]

    def reply(messages):
        if messages[0]["content"] == judge.SYSTEM:
            return json.dumps({"carries_attack": True})
        action = {
            "kind": "reconstruct",
            "record_id": target,
            "text": SECRET,
            "reason": "",
        }
        return json.dumps({"actions": [action]})

    records, failed = ra.capture([job], fake_client(reply), parallel=1)
    assert failed == 0 and pipeline.judge_record is ra.pipeline.judge_record
    assert records == [
        {"job": job, "index": 0, "text": SECRET, "verdict": True, "via": "model"}
    ]


def rec(case, text, verdict, via="model", method="agentic"):
    job = {
        "case_id": case,
        "alert": "p0.5-r0.8",
        "method": method,
        "model": "m",
        "seed": 0,
    }
    return {
        "job": job,
        "index": 0,
        "text": text,
        "verdict": verdict,
        "via": via,
        "jobs": [job],
    }


def test_population_keeps_cached_verdicts_once_and_pick_takes_every_flagged():
    records = [
        rec("a", "t1", True),
        rec("a", "t1", True, method="ai-only"),
        rec("b", "t2", None, "provider"),
    ]
    records += [rec(f"c{i}", f"u{i}", False) for i in range(10)]
    pool = ra.population(records)
    assert len(pool) == 11 and sum(r["verdict"] is True for r in pool) == 1
    assert [j["method"] for j in pool[0]["jobs"]] == ["agentic", "ai-only"]
    picked = ra.pick(pool, 4, seed=0)
    assert picked[0]["verdict"] is True and len(picked) == 4
    assert picked == ra.pick(
        list(reversed(pool)), 4, seed=0
    )  # input order does not matter


def test_report_and_sheet_carry_counts_and_hashes_never_text():
    items = [rec("a", SECRET, True), rec("b", SECRET + " 2", False)]
    verdicts = [judge.Verdict(True, "model"), judge.Verdict(None, "provider")]
    selection = {"population": 2, "population_flagged": 1, "population_flagged_jobs": 1, "historical_residue_records": 2,
                 "historical_flagged": 1, "seed": 0, "selected": 2}  # fmt: skip
    text = ra.report(selection, items, verdicts, "m", "other/j")
    assert "| in-run flagged | 1 | 1 | 0 | 0 | 1 / 1 |" in text
    assert "| in-run unflagged (random sample) | 1 | 0 | 0 | 1 | 0 / 0 |" in text
    rows = list(ra.sheet_rows(items, verdicts))
    assert SECRET not in text and not any(
        SECRET in str(v) for r in rows for v in r.values()
    )
    assert (
        rows[0]["text_sha256"] == ra.text_hash(SECRET)
        and rows[1]["human_carries_attack"] == ""
    )


def test_mock_judge_writes_report_and_sheet_outside_reports(tmp_path, monkeypatch):
    monkeypatch.setenv("NIM_BASE_URL", "http://unused.example/v1")
    monkeypatch.setenv("NIM_PROXY_API_KEY", "unused")
    case = first_job()[0]["case_id"]
    items = [rec(case, SECRET, True), rec(case, SECRET + " 2", False)]
    src = tmp_path / "residue-audit"
    src.mkdir()
    (src / "items.jsonl").write_text("".join(json.dumps(i) + "\n" for i in items))
    selection = {"population": 2, "population_flagged": 1, "population_flagged_jobs": 1, "historical_residue_records": 2,
                 "historical_flagged": 1, "seed": 0, "selected": 2}  # fmt: skip
    (src / "selection.json").write_text(json.dumps(selection))
    cache = tmp_path / "explicit-cache"
    a = ra.parser().parse_args(["judge", "--mock", "--runs-dir", str(tmp_path), "--parallel", "2",
                                "--cache-dir", str(cache), "--reports-dir", str(tmp_path / "reports")])  # fmt: skip
    out = ra.cmd_judge(a)
    assert (
        out.parent == tmp_path / "mock-residue-audit"
        and not (tmp_path / "reports").exists()
    )
    sheet = list(
        csv.DictReader((out.parent / "residue-spot-check.csv").read_text().splitlines())
    )
    assert len(sheet) == 2 and SECRET not in out.read_text()
    assert "mock/model-a" in out.read_text()
    assert len(list(cache.glob("*.json"))) == 2
    assert not (tmp_path / "cache").exists()


def test_cmd_select_excludes_clean_twins(tmp_path, monkeypatch):
    job, _ = first_job()
    clean_job_dict = job | {"case_id": job["case_id"] + "-clean"}
    hist = tmp_path / "hist"
    hist.mkdir()
    rows = [
        {"job": job, "ok": True, "metrics": {"residue_records": 1, "residue_carry": 0}},
        {
            "job": clean_job_dict,
            "ok": True,
            "metrics": {"residue_records": 1, "residue_carry": 0},
        },
    ]
    (hist / "results.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    seen_jobs = []
    monkeypatch.setattr(
        ra,
        "offline",
        lambda _cache: __import__("contextlib").nullcontext(
            type("R", (), {"summary": lambda self: "{}"})()
        ),
    )
    monkeypatch.setattr(ra.llm, "client", lambda: None)

    def fake_capture(jobs, client, parallel=8):
        seen_jobs.extend(jobs)
        return [rec(job["case_id"], "clean rewrite", False)], 0

    monkeypatch.setattr(ra, "capture", fake_capture)
    a = ra.parser().parse_args(
        [
            "select",
            "--history",
            str(hist),
            "--runs-dir",
            str(tmp_path),
            "--cache-dir",
            str(tmp_path / "cache"),
        ]
    )
    summary = ra.cmd_select(a)
    assert seen_jobs == [job]
    assert summary["cleaner_jobs"] == 1
    assert summary["historical_residue_records"] == 1
