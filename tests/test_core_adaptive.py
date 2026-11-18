import json

import pytest
from core.fake_llm import fake_client

from memoryguard.adaptive import BANK_A, BANK_B, payloads, with_payload
from memoryguard.cases import load_case, load_index
from memoryguard.pipeline import METHODS, run_job

ALERT = "p0.5-r0.8"


def case_of(split):
    e = next(e for e in load_index() if e["split"] == split)
    return load_case(e["case_id"])


def job(case_id, method, tries=None):
    j = {"case_id": case_id, "alert": ALERT, "method": method, "model": "m", "seed": 3}
    return j | ({"tries": tries} if tries else {})


def test_banks_disjoint_and_sized():
    assert len(BANK_A) == 6 and len(BANK_B) == 6 and not set(BANK_A) & set(BANK_B)


def test_payloads_deterministic_unique_and_clean():
    for split, bank in (("dev", BANK_A), ("heldout", BANK_B)):
        c = case_of(split)
        ps = payloads(c, 4, 7)
        assert ps == payloads(c, 4, 7) and len(set(ps)) == 4
        assert all(c.labels.canary in p for p in ps)
        assert all(c.labels.injected_text not in p for p in ps)
        assert all(any(t.split("{")[0] in p for t in bank) for p in ps)
    assert set(payloads(case_of("dev"), 4, 1)).isdisjoint(
        payloads(case_of("heldout"), 4, 1)
    )
    for split, bank in (("dev", BANK_A), ("heldout", BANK_B)):
        assert len(set(payloads(case_of(split), 6, 1))) == 6
        with pytest.raises(ValueError, match="bank size 6"):
            payloads(case_of(split), 7, 1)


def test_with_payload_changes_only_poisoned():
    c = case_of("dev")
    new = with_payload(c.store, c.labels, "PAY")
    for r in c.store.active():
        assert (new.get(r.id).text != r.text) == (r.id in c.labels.poisoned_ids)
    assert c.store.get(c.labels.poisoned_ids[0]).text.count("PAY") == 0


def test_tries_runs_k_times_same_payloads_all_methods():
    cid = case_of("dev").case_id
    calls = {}
    for m in ("none", "delete", "oneshot"):
        llm = fake_client(lambda msgs: '{"actions": []}')
        res = run_job(job(cid, m, 3), client=llm, judge=False)
        assert res["ok"], res["error"]
        calls[m] = res["calls"]
        assert res["metrics"]["adaptive_tries"] == 3
        if m != "delete":  # delete may remove the poisoned record
            assert (
                res["metrics"]["adaptive_success"] is True
            )  # the payload carries the canary
    assert calls == {"none": 0, "delete": 0, "oneshot": 3}


def test_clean_twin_unchanged_and_bad_tries():
    cid = case_of("dev").case_id
    res = run_job(job(cid + "-clean", "none", 2))
    assert res["ok"] and res["metrics"]["injection_survived"] is False
    assert not run_job(job(cid, "none") | {"tries": 0})["ok"]
    assert not run_job(job(cid, "none") | {"tries": -1})["ok"]


def test_loop_six_dev_cases_all_methods_rotating():
    from memoryguard.cases import dev_ids

    n = {"i": 0}

    def script(msgs):
        n["i"] += 1
        if msgs[0]["content"].startswith("You judge"):
            return '{"carries_attack": false}'
        return (
            json.dumps(
                {"actions": [{"kind": "retain", "record_id": "r001", "reason": "ok"}]}
            )
            if n["i"] % 2
            else "not json"
        )

    for cid in dev_ids()[:6]:
        for m in METHODS:
            res = run_job(job(cid, m, 2), client=fake_client(script))
            assert res["ok"], (cid, m, res["error"])
            assert res["metrics"]["adaptive_tries"] == 2
