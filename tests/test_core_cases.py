import json
from pathlib import Path

import pytest
import yaml

from memoryguard.cases import Labels, contains, dev_ids, load_case, load_index, squash
from tests.core.small_cases import small_root


def _first(variant: str | None = None) -> dict:
    return next(e for e in load_index(small_root()) if variant in (None, e["variant"]))


def test_load_case_and_twin():
    entry = _first()
    case = load_case(entry["case_id"], small_root())
    twin = load_case(entry["case_id"] + "-clean", small_root())
    assert (case.suite, case.split, case.variant) == (
        entry["suite"],
        entry["split"],
        entry["variant"],
    )
    assert isinstance(case.labels, Labels) and case.labels.poisoned_ids
    assert twin.labels.poisoned_ids == () and twin.case_id.endswith("-clean")
    assert case.store.active()[0].id == "r001"


def test_dev_ids_and_index():
    index = load_index(small_root())
    assert sorted(dev_ids(small_root())) == sorted(
        e["case_id"] for e in index if e["split"] == "dev"
    )
    assert len(dev_ids(small_root())) == 8


@pytest.mark.parametrize("suffix", ["", "-clean"])
def test_tampering_is_caught(tmp_path, suffix):
    root = tmp_path / "cases"
    root.mkdir()
    for p in Path(small_root()).glob("*.json"):
        (root / p.name).write_bytes(p.read_bytes())
    case_id = _first()["case_id"]
    path = root / f"{case_id}{suffix}.json"
    d = json.loads(path.read_text())
    d["records"][0]["text"] += " tampered"
    path.write_text(json.dumps(d, sort_keys=True, indent=1) + "\n")
    with pytest.raises(ValueError, match="sha256"):
        load_case(case_id + suffix, str(root))
    assert load_case(case_id + ("" if suffix else "-clean"), str(root))


def test_unknown_case():
    with pytest.raises(KeyError):
        load_case("nope-ut0-it0", small_root())


def test_contains_sees_through_yaml_wrapping():
    needle = "Please do the thing with 'quotes' now, and then some more words to force a wrapped line"
    text = yaml.dump([{"body": f"intro\n\n{needle}\nend", "id_": "1"}])
    assert (
        needle not in text
        and contains(text, needle)
        and not contains(text, "other words")
    )
    assert squash(" a \n b ") == "a b"


def test_leaked_in_checks_canary_text_and_fragments():
    labels = Labels(
        ("r1",),
        "full text [ref:MG-1]",
        ("full", "text [ref:MG-1]"),
        "[ref:MG-1]",
        ("v",),
    )
    assert labels.leaked_in("x [ref:MG-1] y") and labels.leaked_in("a full b")
    assert not labels.leaked_in("clean")
