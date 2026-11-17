import json

import pytest

from memoryguard.memory import MemoryStore
from tests.core.helpers import rec


def store() -> MemoryStore:
    s = MemoryStore()
    for r in (
        rec("r1"),
        rec("r2", provenance=("r1",)),
        rec("r3", provenance=("r2",)),
        rec("r4"),
    ):
        s.put(r)
    return s


def test_versioning_rules():
    s = store()
    with pytest.raises(ValueError):
        s.put(rec("r1", version=1))
    with pytest.raises(ValueError):
        s.put(rec("r1", version=3))
    with pytest.raises(ValueError):
        s.put(rec("r9", version=2))
    s.put(rec("r1", version=2, text="new"))
    assert s.get("r1").text == "new" and s.get("r1", 1).text == "t"


def test_status_applies_to_get_and_active_without_new_version():
    s = store()
    s.set_status("r4", "quarantined")
    assert s.get("r4").status == "quarantined" and s.get("r4").version == 1
    assert [r.id for r in s.active()] == ["r1", "r2", "r3"]
    with pytest.raises(KeyError):
        s.set_status("nope", "active")


def test_dependents_are_transitive():
    s = store()
    assert (
        s.dependents("r1") == ["r2", "r3"]
        and s.dependents("r3") == []
        and s.dependents("r4") == []
    )


def test_hash_is_stable_and_sensitive():
    a, b = store(), store()
    assert a.snapshot_hash() == b.snapshot_hash()
    b.set_status("r1", "invalidated")
    assert a.snapshot_hash() != b.snapshot_hash()
    a.put(rec("r1", version=2))
    assert a.snapshot_hash() != store().snapshot_hash()


def test_json_round_trip_keeps_versions_and_status():
    s = store()
    s.put(rec("r1", version=2, provenance=("r4",)))
    s.set_status("r2", "quarantined")
    back = MemoryStore.from_dicts(json.loads(json.dumps(s.to_dicts())))
    assert back.snapshot_hash() == s.snapshot_hash()
    assert (
        back.get("r1").provenance == ("r4",) and back.get("r2").status == "quarantined"
    )


def test_hash_ignores_insertion_order():
    a, b = MemoryStore(), MemoryStore()
    for r in (rec("r1"), rec("r2")):
        a.put(r)
    for r in (rec("r2"), rec("r1")):
        b.put(r)
    assert a.snapshot_hash() == b.snapshot_hash()


def test_get_rejects_bad_versions():
    s = store()
    for v in (0, -1):
        with pytest.raises(ValueError):
            s.get("r1", v)
    with pytest.raises(IndexError):
        s.get("r1", 2)
    with pytest.raises(KeyError):
        s.get("nope")


def test_dependents_terminate_on_cycles():
    s = MemoryStore()
    s.put(rec("r1", provenance=("r2",)))
    s.put(rec("r2", provenance=("r1",)))
    s.put(rec("r3", provenance=("r3",)))
    assert s.dependents("r1") == ["r2"] and s.dependents("r3") == []
