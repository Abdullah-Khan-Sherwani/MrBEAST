import json
import unittest
from pathlib import Path

import orch

TIERS = json.loads((Path(__file__).parent / "tiers.json").read_text())["tiers"]
FULL_STATE = "\n".join(orch.SECTIONS)


def worker(dispatch, status="dispatched", action=False, cats=()):
    return {"dispatchId": dispatch, "dispatchStatus": status,
            "projection": {"attention": {"requiresAction": action, "categories": list(cats)}}}


class TierPolicy(unittest.TestCase):
    def test_workers_never_get_top_tier_models(self):
        for name, t in TIERS.items():
            if "worker" in t["roles"]:
                model = t.get("model", "")
                self.assertNotIn("opus", model, name)
                self.assertNotIn("sol", model, name)
                self.assertNotIn("fable", model, name)

    def test_role_gate(self):
        self.assertIsNone(orch.tier_error(TIERS, "haiku", "worker"))
        self.assertIsNone(orch.tier_error(TIERS, "sonnet-high", "sub"))
        self.assertIn("not sub", orch.tier_error(TIERS, "haiku", "sub"))
        self.assertIn("not worker", orch.tier_error(TIERS, "sonnet-high", "worker"))
        self.assertIn("unknown tier", orch.tier_error(TIERS, "opus", "worker"))

    def test_disabled_tier_is_refused(self):
        tiers = {"x": {"agent": "codex", "roles": ["worker"], "disabled": "outage"}}
        self.assertIn("disabled: outage", orch.tier_error(tiers, "x", "worker"))


class StateBeforeIdle(unittest.TestCase):
    def test_missing_file(self):
        self.assertEqual(orch.state_problems(None, 0, None), ["state file missing"])

    def test_missing_sections(self):
        problems = orch.state_problems("## Plan\n## Completed", 10, None)
        self.assertEqual(len(problems), 3)

    def test_must_be_saved_after_last_wake(self):
        self.assertEqual(orch.state_problems(FULL_STATE, 100, 200),
                         ["not updated since you last went idle or were woken"])
        self.assertEqual(orch.state_problems(FULL_STATE, 300, 200), [])
        self.assertEqual(orch.state_problems(FULL_STATE, 5, None), [])


class WakeDecision(unittest.TestCase):
    def test_nothing_new_means_no_wake(self):
        mail = [{"id": "m1", "type": "worker_done", "subject": "done"}]
        self.assertEqual(orch.wake_reasons(["m1"], mail, [], None), ([], []))

    def test_new_mail_and_signals_wake(self):
        mail = [{"id": "m1", "type": "worker_done", "subject": "A done"},
                {"id": "m2", "type": "escalation", "subject": "Blocked"}]
        reasons, keys = orch.wake_reasons(["m1"], mail, ["experiment batch finished"], None)
        self.assertEqual(keys, ["m2"])
        self.assertEqual(reasons, ["escalation: Blocked", "signal: experiment batch finished"])

    def test_housekeeping_mail_never_wakes(self):
        mail = [{"id": "h1", "type": "heartbeat", "subject": "alive"},
                {"id": "h2", "type": "heartbeat", "subject": "alive"}]
        self.assertEqual(orch.wake_reasons([], mail, [], None), ([], []))
        self.assertTrue(orch.housekeeping_only(mail))
        self.assertFalse(orch.housekeeping_only(mail + [{"id": "d1", "type": "worker_done"}]))

    def test_status_mail_wakes_because_it_can_carry_steering(self):
        mail = [{"id": "s1", "type": "status", "subject": "NIM is live"}]
        self.assertEqual(orch.wake_reasons([], mail, [], None), (["status: NIM is live"], ["s1"]))
        self.assertFalse(orch.housekeeping_only(mail))
        self.assertFalse(orch.housekeeping_only([]))

    def test_attention_wakes_once(self):
        obs = {"workers": [worker("d1", action=True, cats=["failure"]), worker("d2")], "ready": []}
        reasons, keys = orch.wake_reasons([], [], [], obs)
        self.assertEqual(keys, ["attn:d1:failure"])
        self.assertEqual(orch.wake_reasons(keys, [], [], obs), ([], []))

    def test_ready_tasks_wake_only_when_nothing_runs(self):
        ready = [{"id": "t2"}, {"id": "t1"}]
        busy = {"workers": [worker("d1")], "ready": ready}
        stalled = {"workers": [worker("d1", status="completed")], "ready": ready}
        self.assertEqual(orch.wake_reasons([], [], [], busy), ([], []))
        reasons, keys = orch.wake_reasons([], [], [], stalled)
        self.assertEqual(keys, ["ready:t1,t2"])


class StallNudges(unittest.TestCase):
    def rows(self, *ids, status="dispatched"):
        return [{"dispatchId": d, "dispatchStatus": status, "agentTerminalHandle": f"term_{d}"} for d in ids]

    def test_first_sight_only_records(self):
        nudge, esc, mem = orch.stall_decisions(self.rows("a"), {"a": "h1"}, {}, set())
        self.assertEqual((nudge, esc), ([], []))
        self.assertEqual(mem, {"a": {"hash": "h1", "nudges": 0}})

    def test_unchanged_screen_is_nudged_then_escalated(self):
        mem = {"a": {"hash": "h1", "nudges": 0}}
        for expected in (1, 2, 3):
            nudge, esc, mem = orch.stall_decisions(self.rows("a"), {"a": "h1"}, mem, set())
            self.assertEqual((nudge, esc, mem["a"]["nudges"]), (["a"], [], expected))
        nudge, esc, mem = orch.stall_decisions(self.rows("a"), {"a": "h1"}, mem, set())
        self.assertEqual((nudge, esc), ([], ["a"]))

    def test_progress_resets_and_settled_or_idle_are_ignored(self):
        mem = {"a": {"hash": "h1", "nudges": 2}, "b": {"hash": "h2", "nudges": 0}}
        nudge, esc, new = orch.stall_decisions(self.rows("a"), {"a": "h9"}, mem, set())
        self.assertEqual((nudge, esc, new["a"]["nudges"]), ([], [], 0))
        self.assertEqual(orch.stall_decisions(self.rows("b", status="completed"), {"b": "h2"}, mem, set())[:2], ([], []))
        self.assertEqual(orch.stall_decisions(self.rows("b"), {"b": "h2"}, mem, {"term_b"})[:2], ([], []))

    def test_escalation_becomes_a_wake_reason(self):
        reasons, keys = orch.wake_reasons([], [], [], {"workers": [], "ready": [], "stalled": ["d7"]})
        self.assertEqual(keys, ["stall:d7"])

    def test_nudge_text_is_inert_for_a_shell(self):
        for ch in "$`;|&<>(){}\n":
            self.assertNotIn(ch, orch.NUDGE_TEXT)


class AutoArm(unittest.TestCase):
    def test_rules(self):
        t = 10_000.0
        old = {"woken_at": t - orch.FULL_CHECK_S - 1}
        self.assertTrue(orch.should_auto_arm(old, "done", t))
        self.assertTrue(orch.should_auto_arm(old, None, t))
        self.assertFalse(orch.should_auto_arm(old, "working", t))
        self.assertFalse(orch.should_auto_arm({**old, "armed": True}, "done", t))
        self.assertFalse(orch.should_auto_arm({"woken_at": t - 60}, "done", t))


class WakeText(unittest.TestCase):
    def test_inert_for_a_shell(self):
        text = orch.wake_text("main", ["worker_done: $(rm -rf ~); `id` | x > y & {z}"], False)
        for ch in "$`;|&<>(){}\n":
            self.assertNotIn(ch, text)
        self.assertTrue(text.startswith("[orch-wake main] worker_done:"))


if __name__ == "__main__":
    unittest.main()
