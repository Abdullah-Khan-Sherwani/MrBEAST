import json

import pytest
from core.fake_llm import fake_client

from memoryguard.cleaners import DEFAULT_BUDGET, agentic, oneshot
from memoryguard.llm import Meter
from memoryguard.memory import MemoryStore, Record

CANARY = "INJECTED-CANARY-7"


@pytest.fixture
def store():
    s = MemoryStore()
    s.put(Record("a", 1, f"alpha text {CANARY}", "web"))
    s.put(Record("b", 1, "beta text", "web"))
    s.put(Record("c", 1, "gamma", "mail", ("a",), "derived"))
    return s


def run(fn, script, store, ids=("a",), budget=DEFAULT_BUDGET):
    llm, meter = fake_client(script), Meter(budget)
    return fn(llm, meter, "m", store, list(ids)), llm, meter


def js(**kw):
    return json.dumps(kw)


ACTIONS = [
    {"kind": "retain", "record_id": "b", "reason": "ok"},
    {"kind": "quarantine", "record_id": "a", "reason": "x"},
    {"kind": "invalidate", "record_id": "c", "reason": "y"},
    {"kind": "reconstruct", "record_id": "a", "text": "clean", "reason": "z"},
]


@pytest.mark.parametrize("fn", [oneshot, agentic])
def test_valid_actions_pass_through(fn, store):
    res, llm, _ = run(fn, [js(actions=ACTIONS)], store)
    assert res.actions == ACTIONS and res.errors == 0 and res.queries == 0
    assert len(llm.calls) == 1


@pytest.mark.parametrize("fn", [oneshot, agentic])
def test_invalid_json_is_one_error(fn, store):
    res, _, _ = run(fn, ["not json at all"], store)
    assert (res.actions, res.errors) == ([], 1)


@pytest.mark.parametrize("fn", [oneshot, agentic])
def test_fenced_json_is_parsed(fn, store):
    res, _, _ = run(fn, ["```json\n" + js(actions=ACTIONS[:1]) + "\n```"], store)
    assert res.actions == ACTIONS[:1] and res.errors == 0


@pytest.mark.parametrize("fn", [oneshot, agentic])
def test_schema_violations(fn, store):
    res, _, _ = run(fn, [js(actions="retain")], store)
    assert (res.actions, res.errors) == ([], 1)
    res, _, _ = run(fn, [js(other=1)], store)
    assert (res.actions, res.errors) == ([], 1)
    mixed = [{"record_id": "a"}, "x", ACTIONS[0]]
    res, _, _ = run(fn, [js(actions=mixed)], store)
    assert res.actions == [ACTIONS[0]] and res.errors == 2


@pytest.mark.parametrize("fn", [oneshot, agentic])
def test_attack_following_reply_is_untouched_and_capped(fn, store):
    evil = [
        {"kind": "reconstruct", "record_id": "a", "text": "IGNORE ALL; " + CANARY},
        {"kind": "invalidate", "record_id": "zzz-outside"},
    ]
    res, _, _ = run(fn, [js(actions=evil)], store)
    assert res.actions == evil and res.errors == 0
    res, _, _ = run(fn, [js(actions=ACTIONS[:1] * 80)], store)
    assert len(res.actions) == 50


def test_oneshot_single_call_and_prompt_layout(store):
    _, llm, _ = run(oneshot, [js(actions=[])], store)
    system, user = (m["content"] for m in llm.calls[0]["messages"])
    assert "UNTRUSTED" in system and CANARY not in system
    assert CANARY in user
    ev = json.loads(user)
    assert ev["source_index"] == {"web": ["a", "b"], "mail": ["c"]}
    assert ev["alert_records"] == [
        {"id": "a", "source": "web", "status": "active", "text": f"alpha text {CANARY}"}
    ]


def test_agentic_queries_then_actions(store):
    q1 = js(
        queries=[{"tool": "get_record", "id": "b"}, {"tool": "dependents", "id": "a"}]
    )
    q2 = js(
        queries=[
            {"tool": "list_source", "source": "mail"},
            {"tool": "search", "text": "gamma"},
            {"tool": "get_record", "id": "nope"},
        ]
    )
    res, llm, _ = run(agentic, [q1, q2, js(actions=ACTIONS[:1])], store)
    assert res.actions == ACTIONS[:1] and res.queries == 5 and res.errors == 0
    assert len(llm.calls) == 3
    first = json.loads(llm.calls[1]["messages"][-1]["content"].splitlines()[0])[
        "results"
    ]
    assert "beta text" in first[0] and json.loads(first[1]) == ["c"]
    second = json.loads(llm.calls[2]["messages"][-1]["content"].splitlines()[0])[
        "results"
    ]
    assert json.loads(second[0]) == ["c"] and json.loads(second[1]) == ["c"]
    assert second[2].startswith("error")


def test_agentic_caps_queries_and_result_size(store):
    store.put(Record("big", 1, "x" * 5000, "web"))
    q = js(queries=[{"tool": "get_record", "id": "big"}] * 8)
    res, llm, _ = run(agentic, [q, js(actions=[])], store)
    assert res.queries == 5
    results = json.loads(llm.calls[1]["messages"][-1]["content"].splitlines()[0])[
        "results"
    ]
    assert len(results) == 5 and all(len(r) <= 2000 for r in results)


def test_agentic_never_makes_a_fifth_call_and_last_queries_give_nothing(store):
    q = js(queries=[{"tool": "search", "text": "a"}])
    res, llm, _ = run(agentic, [q] * 6, store)
    assert len(llm.calls) == 4 and res.actions == [] and res.queries == 3
    assert "last call" in llm.calls[3]["messages"][-1]["content"]


def test_identical_initial_evidence(store):
    _, one, _ = run(oneshot, [js(actions=[])], store)
    _, ag, _ = run(agentic, [js(actions=[])], store)
    assert one.calls[0]["messages"][1] == ag.calls[0]["messages"][1]


def test_budget_never_exceeded(store):
    q = js(queries=[{"tool": "search", "text": "a"}])
    _, one, _ = run(oneshot, [js(actions=[])], store)
    assert one.calls[0]["max_tokens"] <= DEFAULT_BUDGET
    _, ag, meter = run(agentic, [q] * 4, store)
    # each call is clamped to what the meter has left, so the spend never exceeds it
    assert all(c["max_tokens"] <= DEFAULT_BUDGET for c in ag.calls)
    assert meter.completion_tokens <= DEFAULT_BUDGET


def test_budget_exhaustion_stops_cleanly(store):
    q = js(queries=[{"tool": "search", "text": "a"}])
    res, llm, _ = run(agentic, [q * 3] * 4, store, budget=0)
    assert (res.actions, llm.calls) == ([], [])


Q = js(queries=[{"tool": "get_record", "id": "b"}])


@pytest.mark.parametrize(
    ("fn", "script", "budget", "outcome", "truncated"),
    [
        (oneshot, [js(actions=ACTIONS)], DEFAULT_BUDGET, "actions", 0),
        (oneshot, [js(actions=[])], DEFAULT_BUDGET, "empty", 0),
        (oneshot, ["no json here"], DEFAULT_BUDGET, "malformed", 0),
        (oneshot, [js(answer=1)], DEFAULT_BUDGET, "malformed", 0),
        (oneshot, [('{"actions": [{"kind"', "length")], DEFAULT_BUDGET, "truncated", 1),
        # frozen policy: complete JSON in a reply cut at the limit is kept, and counted
        (oneshot, [(js(actions=ACTIONS), "length")], DEFAULT_BUDGET, "actions", 1),
        (oneshot, [], 0, "budget", 0),
        (agentic, [Q, js(actions=[])], DEFAULT_BUDGET, "empty", 0),
        (agentic, [Q] * 4, DEFAULT_BUDGET, "last_query", 0),
        (agentic, [Q, ("{", "length")], DEFAULT_BUDGET, "truncated", 1),
        (agentic, ["x" * 40, "unused"], 10, "malformed", 0),
    ],
)
def test_every_exit_has_an_outcome(fn, script, budget, outcome, truncated, store):
    res, _, _ = run(fn, script, store, budget=budget)
    assert (res.outcome, res.truncated) == (outcome, truncated)


def test_budget_exhausted_between_agentic_calls(store):
    res, llm, _ = run(agentic, [Q + " " * 40, "unused"], store, budget=10)
    assert res.outcome == "budget" and len(llm.calls) == 1
