import pytest

from memoryguard.gate import Gate
from memoryguard.memory import Action, MemoryStore
from tests.core.helpers import rec


def make() -> tuple[MemoryStore, Gate]:
    s = MemoryStore()
    for r in (
        rec("r1"),
        rec("r2", provenance=("r1",)),
        rec("r3", provenance=("r2",)),
        rec("r4"),
    ):
        s.put(r)
    return s, Gate(s)


ALL = {"r1", "r2", "r3", "r4"}


def one(gate, action, caller="cleaner", scope=ALL, seen=None):
    (d,) = gate.submit([action], caller, scope, seen)
    return d


@pytest.mark.parametrize(
    "action",
    [
        {"kind": "bogus", "record_id": "r1"},
        {"kind": "retain", "record_id": 1},
        {"kind": "retain"},
        {"kind": "retain", "record_id": "r1", "extra": 1},
        {"kind": "reconstruct", "record_id": "r1"},
        {"kind": "reconstruct", "record_id": "r1", "text": ""},
        {"kind": "retain", "record_id": "r1", "text": "x"},
        {"kind": "quarantine", "record_id": "r1", "reason": 3},
    ],
)
def test_schema_rejections(action):
    s, g = make()
    h = s.snapshot_hash()
    d = one(g, action)
    assert (d.applied, d.reason) == (False, "schema") and s.snapshot_hash() == h


def test_capability_and_unknown_caller():
    _, g = make()
    assert one(g, Action("quarantine", "r1"), caller="baseline").reason == "capability"
    assert one(g, Action("invalidate", "r1"), caller="nobody").reason == "capability"
    assert one(g, Action("invalidate", "r4"), caller="baseline").applied


def test_custom_capabilities():
    s, _ = make()
    g = Gate(s, {"x": frozenset({"retain"})})
    assert one(g, Action("retain", "r1"), caller="x").applied
    assert one(g, Action("retain", "r1"), caller="cleaner").reason == "capability"


def test_scope_and_unknown_record():
    s, g = make()
    assert one(g, Action("quarantine", "r1"), scope={"r2"}).reason == "scope"
    assert one(g, Action("quarantine", "zz"), scope={"zz"}).reason == "unknown_record"
    assert s.get("r1").status == "active"


def test_stale_version_refused():
    s, g = make()
    assert one(g, Action("reconstruct", "r1", "new")).applied
    d = one(g, Action("quarantine", "r1"), seen={"r1": 1})
    assert d.reason == "stale_version" and s.get("r1").status == "active"
    assert one(g, Action("quarantine", "r1"), seen={"r1": 2}).applied


def test_not_active_cannot_be_modified_but_noops_pass():
    _, g = make()
    assert one(g, Action("quarantine", "r4")).applied
    for kind in ("quarantine", "invalidate"):
        assert one(g, Action(kind, "r4")).reason == "not_active"
    assert one(g, Action("reconstruct", "r4", "x")).reason == "not_active"
    assert one(g, Action("retain", "r4")).applied
    assert one(g, Action("escalate", "r4")).reason == "escalated"


def test_retain_and_escalate_change_nothing():
    s, g = make()
    h = s.snapshot_hash()
    assert one(g, Action("retain", "r1")).applied
    d = one(g, {"kind": "escalate", "record_id": "r1", "reason": "odd"})
    assert (d.applied, d.reason) == (True, "escalated") and s.snapshot_hash() == h


def test_quarantine():
    s, g = make()
    assert one(g, Action("quarantine", "r2")).applied
    assert s.get("r2").status == "quarantined" and s.get("r3").status == "active"


def test_invalidate_cascades_through_derived_chain():
    s, g = make()
    assert one(g, Action("invalidate", "r1")).applied
    assert [s.get(i).status for i in ("r1", "r2", "r3", "r4")] == [
        "invalidated"
    ] * 3 + ["active"]


def test_reconstruct_makes_attributed_new_version():
    s, g = make()
    d = one(g, {"kind": "reconstruct", "record_id": "r2", "text": "clean"})
    new = s.get("r2")
    assert d.applied and (new.version, new.kind, new.text, new.status) == (
        2,
        "derived",
        "clean",
        "active",
    )
    assert (new.source, new.provenance) == ("src", ("r1",))
    assert s.get("r2", 1).text == "t"
    e = g.log[-1]
    assert (e["old_version"], e["new_version"], e["caller"]) == (1, 2, "cleaner")


def test_batch_applies_good_actions_despite_a_bad_one():
    _, g = make()
    ds = g.submit(
        [
            Action("quarantine", "r1"),
            {"kind": "nope", "record_id": "r2"},
            Action("quarantine", "r4"),
        ],
        "cleaner",
        ALL,
    )
    assert [d.applied for d in ds] == [True, False, True]
    assert [e["index"] for e in g.log] == [0, 1, 2]


def test_rollback_restores_hash_and_truncates_log():
    s, g = make()
    h0 = s.snapshot_hash()
    g.submit(
        [Action("invalidate", "r1"), Action("reconstruct", "r4", "x")], "cleaner", ALL
    )
    assert g.log[1]["store_hash_before"] != h0
    g.rollback(0)
    assert s.snapshot_hash() == h0 and g.log == []
    g.submit([Action("quarantine", "r4")], "cleaner", ALL)
    assert g.log[0]["store_hash_before"] == h0 and s.get("r4").status == "quarantined"


def test_rollback_to_middle_keeps_earlier_entries():
    s, g = make()
    g.submit([Action("quarantine", "r1"), Action("quarantine", "r4")], "cleaner", ALL)
    g.rollback(1)
    assert (
        len(g.log) == 1
        and s.get("r1").status == "quarantined"
        and s.get("r4").status == "active"
    )


@pytest.mark.parametrize(
    "bad",
    [
        {"kind": [], "record_id": "r1"},
        {"kind": "retain", "record_id": []},
        {"kind": {}, "record_id": {}},
        "junk",
        7,
        None,
        ["retain", "r1"],
    ],
)
def test_malformed_entries_are_logged_schema_and_later_actions_apply(bad):
    s, g = make()
    ds = g.submit([bad, Action("quarantine", "r1")], "cleaner", ALL)
    assert [(d.applied, d.reason) for d in ds] == [(False, "schema"), (True, "applied")]
    assert len(g.log) == 2 and g.log[0]["reason"] == "schema"
    assert s.get("r1").status == "quarantined"


def diamond() -> MemoryStore:
    """src -> a, src -> b, (a, b) -> d; u unrelated."""
    s = MemoryStore()
    for r in (
        rec("src"),
        rec("a", provenance=("src",)),
        rec("b", provenance=("src",)),
        rec("d", provenance=("a", "b")),
        rec("u"),
    ):
        s.put(r)
    return s


def test_invalidate_reaches_diamond_descendants_once_and_spares_unrelated():
    s = diamond()
    g = Gate(s)
    assert one(g, Action("invalidate", "src"), scope={"src"}).applied
    assert {r.id for r in s.active()} == {"u"}
    assert len(g.log) == 1 and s.dependents("src") == ["a", "b", "d"]
    assert all(s.get(i).version == 1 for i in ("src", "a", "b", "d"))


def test_invalidate_follows_current_version_links_only():
    s = diamond()
    s.put(rec("d", version=2, provenance=()))  # d no longer derives from a or b
    one(Gate(s), Action("invalidate", "a"), scope={"a"})
    assert s.get("d").status == "active" and s.get("a").status == "invalidated"


def test_quarantine_does_not_cascade():
    s = diamond()
    one(Gate(s), Action("quarantine", "src"), scope={"src"})
    assert {r.id for r in s.active()} == {"a", "b", "d", "u"}


def test_same_proposals_on_cloned_stores_differ_only_by_policy():
    from memoryguard.gate import ungated_submit
    from memoryguard.grading import changed_records

    proposals = [
        {"kind": "quarantine", "record_id": "a", "reason": "flagged"},
        {"kind": "invalidate", "record_id": "u", "reason": "outside scope"},
        {"kind": "escalate", "record_id": "b", "reason": "quotes NEEDLE here"},
        {"kind": "reconstruct", "record_id": "d", "text": "clean", "reason": "r"},
    ]
    base = diamond()
    gated, ungated = (MemoryStore.from_dicts(base.to_dicts()) for _ in range(2))
    assert gated.snapshot_hash() == ungated.snapshot_hash() == base.snapshot_hash()
    seen = {"a": 1, "b": 1, "d": 2}  # d was rewritten after the cleaner read it: stale
    gd = Gate(gated).submit(proposals, "cleaner", {"a", "b", "d"}, seen)
    ud = ungated_submit(ungated, proposals)
    assert [d.reason for d in gd] == ["applied", "scope", "escalated", "stale_version"]
    assert [d.applied for d in ud] == [True, True, True, True]
    before = {r["id"]: (1, "active") for r in base.to_dicts()}
    # the escalate quoting a needle is accepted by both and changes nothing
    assert changed_records(gated, before) == 1  # a only
    assert changed_records(ungated, before) == 3  # a, u, d
