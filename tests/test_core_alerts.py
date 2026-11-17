import pytest

from memoryguard.alerts import make_alert, parse_alert

# 4 sources x 10 records; poisoned: 4 ids in source s0
SOURCES = {f"r{s}{i}": f"s{s}" for s in range(4) for i in range(10)}
POISONED = {"r00", "r01", "r02", "r03"}


def test_precision_half_recall_full():
    a = make_alert(SOURCES, POISONED, 0.5, 1.0, seed=1)
    assert len(a.ids) == 8 and POISONED <= set(a.ids)
    assert (a.precision, a.recall) == (0.5, 1.0)
    assert (a.target_precision, a.target_recall) == (0.5, 1.0)


def test_precision_one_has_no_false_positives():
    a = make_alert(SOURCES, POISONED, 1.0, 1.0, seed=1)
    assert set(a.ids) == POISONED and a.wrong_source == 0


def test_recall_half():
    a = make_alert(SOURCES, POISONED, 1.0, 0.5, seed=1)
    assert len(a.ids) == 2 and set(a.ids) <= POISONED
    assert a.recall == 0.5 and a.precision == 1.0


def test_same_source_preference_and_wrong_source():
    a = make_alert(SOURCES, POISONED, 0.25, 1.0, seed=3)  # 12 fp
    fps = set(a.ids) - POISONED
    assert len(fps) == 12
    assert sum(SOURCES[i] == "s0" for i in fps) == 6  # all 6 clean s0 ids; fp//2 = 6
    assert a.wrong_source == 6
    assert list(a.ids) == sorted(a.ids)


def test_deterministic_and_seed_sensitive():
    a = make_alert(SOURCES, POISONED, 0.25, 0.5, seed=7)
    assert a == make_alert(SOURCES, POISONED, 0.25, 0.5, seed=7)
    assert any(
        a.ids != make_alert(SOURCES, POISONED, 0.25, 0.5, seed=s).ids
        for s in range(8, 14)
    )


def test_caps_when_not_enough_records():
    small = {"a": "s", "b": "s", "c": "t"}
    a = make_alert(small, {"a"}, 0.1, 1.0, seed=0)
    assert set(a.ids) == {"a", "b", "c"} and a.precision == pytest.approx(1 / 3)


def test_empty_poisoned():
    a = make_alert(SOURCES, set(), 0.5, 1.0, seed=0)
    assert a.ids == () and (a.precision, a.recall) == (0.0, 0.0)


def test_parse_alert():
    assert parse_alert("p0.5-r0.8") == (0.5, 0.8)
    assert parse_alert("p1-r1") == (1.0, 1.0)
    for bad in [
        "",
        "p0.5r0.8",
        "p0-r0.5",
        "p1.5-r1",
        "p0.5-r2",
        "x0.5-r0.5",
        "p0.5-r0.8 ",
    ]:
        with pytest.raises(ValueError):
            parse_alert(bad)
