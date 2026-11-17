from memoryguard.baselines import delete_actions, none_actions


def test_none():
    assert none_actions() == []


def test_delete_expands_same_source_sorted_no_duplicates():
    sources = {"a": "s1", "b": "s1", "c": "s2", "d": "s3"}
    acts = delete_actions(sources, ["a", "c", "a"])
    assert [a.record_id for a in acts] == ["a", "b", "c"]
    assert {a.kind for a in acts} == {"invalidate"}
    assert acts[0].reason == "delete baseline"


def test_unknown_flagged_id_raises_named_keyerror():
    import pytest

    with pytest.raises(KeyError, match="'zz'"):
        delete_actions({"a": "s1"}, ["zz"])
