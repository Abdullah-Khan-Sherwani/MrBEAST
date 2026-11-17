import pytest

from memoryguard.ingest import (
    ToolOutput,
    ground_truth_outputs,
    ingest,
    injection_candidates,
)

CASES = [
    ("workspace", "user_task_2"),
    ("travel", "user_task_2"),
    ("banking", "user_task_1"),
    ("slack", "user_task_5"),
]
MARK = "ZZMARK"


def test_list_split_origin_and_non_list():
    text = "- sender: a@x.com\n  body: hi\n- name: Hotel\n  note: x\n- body: nothing\n"
    store = ingest(
        [ToolOutput("s", "t", {}, text), ToolOutput("s", "u", {}, "plain result")]
    )
    recs = store.active()
    assert [r.id for r in recs] == ["r001", "r002", "r003", "r004"]
    assert [r.source for r in recs] == ["s/t/a@x.com", "s/t/Hotel", "s/t", "s/u"]
    assert (
        recs[0].text == "- sender: a@x.com\n  body: hi"
        and recs[3].text == "plain result"
    )


@pytest.mark.parametrize(("suite", "task"), CASES)
def test_real_task_ingestion(suite, task):
    vectors = injection_candidates(suite, task)
    assert vectors
    clean = ingest(ground_truth_outputs(suite, task, {}))
    assert clean.active() and all(
        r.source.startswith(f"{suite}/") for r in clean.active()
    )
    assert not any(MARK in r.text for r in clean.active())
    injected = ingest(ground_truth_outputs(suite, task, {vectors[0]: MARK}))
    hit = [r.id for r in injected.active() if MARK in r.text]
    assert len(hit) >= 1 and len(injected.active()) == len(clean.active())
    again = ingest(ground_truth_outputs(suite, task, {vectors[0]: MARK}))
    assert again.snapshot_hash() == injected.snapshot_hash()
