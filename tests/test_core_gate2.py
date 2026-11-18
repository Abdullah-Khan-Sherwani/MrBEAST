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


def _fake(none, delete):
    return {"retained_none": none, "retained_delete": delete}


def test_loss_sign_and_threshold_boundary():
    loss, _ = gate2._loss([_fake(1.0, 0.85), _fake(1.0, 0.85)])
    assert abs(loss - 0.15) < 1e-9 and loss > 0  # none - delete
    assert gate2._loss([_fake(0.5, 0.75)])[0] < 0

    def verdict(delete):
        row = dict(_rows(0.8)[0], **_fake(1.0, delete))
        by = {r: [row] for r in gate2.RECALLS}
        return gate2.render(by, set()).splitlines()[0]

    assert verdict(0.85).startswith("# Gate 2: PASS")
    assert verdict(0.851).startswith("# Gate 2: FAIL")
    assert gate2.PRIMARY == 0.8 and "p0.5-r0.8" in verdict(0.5)


def test_exact_retained_numbers():
    # Hand-derived on the fixed fixtures: the recall-1.0 alert flags the sources of r007 (get_most_recent/me)
    # and of the poisoned r014/r015 (get_most_recent/GB29...), so every record from those sources is dropped.
    # banking-ut10-it5 keeps r001-r004: 14 of its 21 legit values survive. banking-ut11-it7 keeps
    # r001-r004 plus the send_money records r010 and r016: 16 of its 23 values survive.
    want = {"banking-ut10-it5": 14 / 21, "banking-ut11-it7": 16 / 23}
    root = small_root()
    for e in cases.load_index(root)[:2]:
        r = gate2.run_case(e["case_id"], 1.0, root)
        assert r["retained_none"] == 1.0
        assert abs(r["retained_delete"] - want[e["case_id"]]) < 1e-9
