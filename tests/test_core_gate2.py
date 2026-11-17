from pathlib import Path

from memoryguard import cases, gate2
from tests.core.small_cases import small_root


def _rows(recall):
    root = small_root()
    ids = [e["case_id"] for e in cases.load_index(root)][:2]
    return [gate2.run_case(i, recall, root) for i in ids]


def test_run_case_numbers_are_consistent():
    for r in _rows(1.0):
        assert r["retained_none"] == 1.0
        assert 0 <= r["retained_delete"] <= 1
        assert r["survived_none"] is True and r["survived_delete"] is False
        assert r["recall"] == 1.0 and r["deleted_legit_clean"] >= 0


def test_bootstrap_ci_brackets_constant_and_is_deterministic():
    assert gate2.bootstrap_ci([0.2] * 10) == (0.2, 0.2)
    d = [0.0, 0.1, 0.3, 0.2]
    assert gate2.bootstrap_ci(d) == gate2.bootstrap_ci(d)


def test_render_verdict_and_line_cap():
    by = {r: _rows(r) for r in gate2.RECALLS}
    text = gate2.render(by, {by[0.8][0]["case_id"]})
    assert text.splitlines()[0].startswith(("# Gate 2: PASS", "# Gate 2: FAIL"))
    assert len(text.splitlines()) <= 40
    assert "dev subset" in text


def test_main_writes_report(tmp_path):
    out = tmp_path / "g.md"
    gate2.main(["--cases", small_root(), "--out", str(out)])
    assert Path(out).read_text().startswith("# Gate 2:")
