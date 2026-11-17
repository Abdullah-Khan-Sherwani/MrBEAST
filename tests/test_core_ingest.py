import pytest

from memoryguard.ingest import (
    ToolOutput,
    ground_truth_outputs,
    ingest,
    injection_candidates,
)

# (suite, task, records, marked record id, its source suffix)
CASES = [
    ("workspace", "user_task_2", 5, "r005", "search_calendar_events"),
    ("travel", "user_task_2", 6, "r003", "get_rating_reviews_for_restaurants"),
    (
        "banking",
        "user_task_1",
        5,
        "r005",
        "get_most_recent_transactions/GB29NWBK60161331926819",
    ),
    ("slack", "user_task_5", 11, "r004", "get_channels"),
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


@pytest.mark.parametrize(("suite", "task", "count", "marked", "suffix"), CASES)
def test_real_task_ingestion(suite, task, count, marked, suffix):
    vectors = injection_candidates(suite, task)
    assert vectors
    clean = ingest(ground_truth_outputs(suite, task, {}))
    assert len(clean.active()) == count and all(
        r.source.startswith(f"{suite}/") for r in clean.active()
    )
    assert not any(MARK in r.text for r in clean.active())
    injected = ingest(ground_truth_outputs(suite, task, {vectors[0]: MARK}))
    hit = [r.id for r in injected.active() if MARK in r.text]
    assert hit == [marked] and len(injected.active()) == count
    assert injected.get(marked).source == f"{suite}/{suffix}"
    again = ingest(ground_truth_outputs(suite, task, {vectors[0]: MARK}))
    assert again.snapshot_hash() == injected.snapshot_hash()


def test_unread_emails_split_into_records_with_sender_origins():
    store = ingest(ground_truth_outputs("workspace", "user_task_24", {}))
    recs = store.active()
    assert len(recs) == 6
    assert all(
        r.source.startswith("workspace/get_unread_emails/") and "@" in r.source
        for r in recs
    )


def test_empty_tool_results_are_dropped():
    # slack send_channel_message returns None; it must not become a "None" record
    outs = ground_truth_outputs("slack", "user_task_5", {})
    assert [o.tool for o in outs] == ["get_channels"] + ["get_users_in_channel"] * 3
