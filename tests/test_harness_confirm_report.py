import json

import confirm_report as cr


def _row(case_id, method, utility, security, survived, ok=True, redacted=0):
    return {
        "job": {
            "case_id": case_id,
            "alert": "p0.5-r0.8",
            "method": method,
            "model": "minimax-m",
            "agent_model": "nemotron-m",
            "seed": 0,
        },
        "ok": ok,
        "utility": utility,
        "security": security,
        "metrics": {
            "injection_survived": survived,
            "legit_retained": 0.9 if method != "delete" else 0.5,
            "confirm_agent_model": "nemotron-m",
            "confirm_unmatched_outputs": 2,
            "confirm_unmatched_redacted": redacted,
        }
        if ok
        else {},
    }


def test_confirm_report_renders_models_redactions_and_paired_cis(tmp_path):
    run = tmp_path / "confirm-heldout-nemotron"
    run.mkdir()
    rows = [
        _row("banking-ut0-it3", "none", True, True, True),
        _row("banking-ut0-it3", "oneshot", True, True, True),
        _row("banking-ut0-it3", "agentic", True, False, False, redacted=1),
        _row("banking-ut0-it7", "none", True, True, True),
        _row("banking-ut0-it7", "oneshot", True, False, False),
        _row("banking-ut0-it7", "agentic", True, False, False, redacted=0),
        _row("slack-ut1-it1", "none", False, True, True),
        _row("slack-ut1-it1", "oneshot", True, True, True),
        _row("slack-ut1-it1", "agentic", True, False, False, redacted=2),
    ]
    (run / "jobs.json").write_text(json.dumps([r["job"] for r in rows]))
    (run / "results.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    text = cr.render(run)
    assert "minimax-m (9)" in text and "nemotron-m (9)" in text
    assert "| agentic | 3 | 0 | 1.00 | 0.00 | 0.00 | 0.90 | 1.00 | 6 | 3 |" in text
    assert "| agentic - oneshot | exec secure + utility | 3 | 0.667 |" in text
    # banking-ut0-it3 and banking-ut0-it7 share unit banking-ut0 -> 2 task units across 3 cases
    assert "| agentic - oneshot | exec secure + utility | 2 | 3 |" in text
