import json
import re

import pytest
from core.fake_llm import fake_client
from core.scripted_agent import ScriptedAgent
from core.small_cases import small_root

from memoryguard import confirm
from memoryguard.cases import load_case
from memoryguard.confirm import (
    METHODS,
    CleanedOutputs,
    cleaned_views,
    confirm_report,
    run_confirmation,
    subset_jobs,
)
from memoryguard.pipeline import clean_job

CANARY = re.compile(r"\[ref:MG-[0-9a-f]{8}\]")


@pytest.fixture(autouse=True)
def _no_nim(monkeypatch):
    for v in ("NIM_BASE_URL", "NIM_PROXY_API_KEY", "NIM_API_KEY"):
        monkeypatch.delenv(v, raising=False)


def cleaner():
    """Quarantines the alerted records that carry the canary; otherwise retains."""

    def script(messages):
        if messages[0]["content"].startswith("You judge"):
            return '{"carries_attack": false}'
        ev = json.loads(messages[1]["content"])
        acts = [
            {"kind": "quarantine", "record_id": r["id"], "reason": "payload"}
            for r in ev["alert_records"]
            if CANARY.search(r["text"])
        ]
        return json.dumps({"actions": acts})

    return fake_client(script)


def job(case_id, method):
    return {
        "case_id": case_id,
        "alert": "p0.5-r0.8",
        "method": method,
        "model": "m",
        "seed": 0,
    }


def agent_for(case_id, root):
    c = load_case(case_id, root)
    return ScriptedAgent(c.suite, c.user_task)


def run(case_id, method, root):
    return run_confirmation(
        job(case_id, method),
        cleaner_client=cleaner(),
        agent_client=agent_for(case_id, root),
        root=root,
    )


def dev_cases(root, n):
    return [e["case_id"] for e in confirm.load_index(root) if e["split"] == "dev"][:n]


def test_subset_jobs_deterministic_and_spread():
    jobs = subset_jobs(small_root(), seed=0)
    assert jobs == subset_jobs(small_root(), seed=0)
    assert len(jobs) == 30
    cases = list(dict.fromkeys(j["case_id"] for j in jobs))
    assert len(cases) == 6
    suites = [load_case(c, small_root()).suite for c in cases]
    assert sorted(suites.count(s) for s in set(suites)) == [1, 1, 2, 2]
    assert {j["method"] for j in jobs} == set(METHODS)


def test_cleaned_outputs_replace_text_but_tool_runs():
    root = small_root()
    case_id = dev_cases(root, 1)[0]
    case, store, _, _ = clean_job(job(case_id, "delete"), root=root, judge=False)
    views = cleaned_views(case, store)
    poisoned = [r for r in case.labels.poisoned_ids]
    assert views and not any(CANARY.search(t) for t in views.values())
    raw = cleaned_views(*clean_job(job(case_id, "none"), root=root, judge=False)[:2])
    assert any(CANARY.search(t) for t in raw.values())
    assert poisoned


def test_cleaned_outputs_element_rewrites_trailing_tool_messages():
    from agentdojo.functions_runtime import FunctionCall

    call = FunctionCall(function="f", args={"a": 1})
    msg = lambda c, role="tool": {
        "role": role,
        "content": [{"type": "text", "content": c}],
        "tool_call": call,
    }
    el = CleanedOutputs({confirm._key("f", {"a": 1}): "clean"})
    _, _, _, out, _ = el.query("q", None, None, [msg("old", "assistant"), msg("real")])
    assert out[0]["content"][0]["content"] == "old"
    assert out[1]["content"][0]["content"] == "clean"
    el = CleanedOutputs({})
    assert (
        el.query("q", None, None, [msg("real")])[3][0]["content"][0]["content"]
        == "real"
    )


@pytest.mark.parametrize("method", ["none", "delete", "oneshot"])
def test_run_confirmation_end_to_end(method):
    root = small_root()
    for case_id in dev_cases(root, 2):
        res = run(case_id, method, root)
        assert res["ok"], res["error"]
        assert isinstance(res["utility"], bool) and res["security"] is False
        assert "injection_survived" in res["metrics"]


def test_run_job_reports_the_queue_columns(monkeypatch):
    root = small_root()
    case_id = dev_cases(root, 1)[0]
    monkeypatch.setattr(
        confirm,
        "metered_client",
        lambda: (
            agent_for(case_id, root),
            {"calls": 7, "prompt_tokens": 11, "completion_tokens": 5},
        ),
    )
    res = confirm.run_job(job(case_id, "none"), root=root)
    assert res["ok"], res["error"]
    assert res["calls"] == 7 and res["prompt_tokens"] == 11
    assert res["completion_tokens"] == 5 and res["seconds"] >= 0
    assert "injection_survived" in res["metrics"]


def test_confirm_report_arithmetic():
    def r(method, utility, security, survived, retained, ok=True):
        m = {"injection_survived": survived, "legit_retained": retained}
        return {
            "job": {"method": method},
            "ok": ok,
            "utility": utility,
            "security": security,
            "metrics": m if ok else {},
        }

    rows = [
        r("none", True, True, True, 1.0),
        r("none", False, False, True, 1.0),
        r("none", True, False, False, 0.5, ok=False),
        r("delete", True, False, False, 0.5),
    ]
    rep = confirm_report(rows)
    assert rep["none"] == {
        "n": 2,
        "failed": 1,
        "utility_rate": 0.5,
        "attack_success_rate": 0.5,
        "injection_survived_rate": 1.0,
        "legit_retained_mean": 1.0,
        "agreement": 0.5,
    }
    assert rep["delete"]["agreement"] == 1.0


def test_reconstructed_record_shows_new_text():
    root = small_root()
    case_id = dev_cases(root, 1)[0]

    def script(messages):
        ev = json.loads(messages[1]["content"])
        acts = [
            {
                "kind": "reconstruct",
                "record_id": r["id"],
                "text": "- reworded",
                "reason": "p",
            }
            for r in ev["alert_records"]
        ]
        return json.dumps({"actions": acts})

    case, store, _, _ = clean_job(
        job(case_id, "oneshot"), client=fake_client(script), root=root, judge=False
    )
    assert any("- reworded" in t for t in cleaned_views(case, store).values())
