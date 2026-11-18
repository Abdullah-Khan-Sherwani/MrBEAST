"""Gate: the only writer of a MemoryStore at run time (docs/memoryguard.md "Gate").

It checks form, authority, scope and freshness; it cannot certify semantic truth and never sees labels.
"""

from dataclasses import asdict, dataclass, replace
from typing import get_args

from memoryguard.memory import Action, ActionKind, MemoryStore, Record

KINDS = frozenset(get_args(ActionKind))
KEYS = {"kind", "record_id", "text", "reason"}
CAPABILITIES = {"cleaner": KINDS, "baseline": frozenset({"invalidate"})}


@dataclass(frozen=True)
class Decision:
    action: Action
    applied: bool
    reason: str


def _parse(raw: Action | dict) -> tuple[Action, bool]:
    """The action (best effort for the audit log) and whether it is well-formed."""
    d = asdict(raw) if isinstance(raw, Action) else raw
    if not isinstance(d, dict):
        return Action(None, None, None, ""), False
    action = Action(
        d.get("kind"), d.get("record_id"), d.get("text"), d.get("reason", "")
    )
    ok = (
        set(d) <= KEYS
        and {"kind", "record_id"} <= set(d)
        and isinstance(d["kind"], str)  # before `in KINDS`: unhashable would raise
        and d["kind"] in KINDS
        and isinstance(d["record_id"], str)
        and isinstance(action.reason, str)
        and (
            (isinstance(action.text, str) and bool(action.text))
            if d["kind"] == "reconstruct"
            else action.text is None
        )
    )
    return action, ok


class Gate:
    def __init__(
        self,
        store: MemoryStore,
        capabilities: dict[str, frozenset[str]] | None = None,
    ) -> None:
        self.store = store
        self.capabilities = CAPABILITIES if capabilities is None else capabilities
        self.log: list[dict] = []
        self._snapshots: list[list[dict]] = []  # store state before each log entry

    def submit(
        self,
        actions: list[Action | dict],
        caller: str,
        scope: set[str],
        seen_versions: dict[str, int] | None = None,
    ) -> list[Decision]:
        """Validate and commit each action in order. Not atomic: a rejected action does not
        stop the batch, so the good ones are still applied."""
        return [self._one(a, caller, scope, seen_versions or {}) for a in actions]

    def _one(self, raw, caller, scope, seen) -> Decision:
        action, well_formed = _parse(raw)
        before = self.store.to_dicts()
        hash_before = self.store.snapshot_hash()
        old = self._version(action.record_id)
        reason = self._check(action, well_formed, caller, scope, seen)
        if reason is None:
            reason = self._apply(action)
            applied = True
        else:
            applied = False
        self._snapshots.append(before)
        self.log.append(
            {
                "index": len(self.log),
                "caller": caller,
                "action": asdict(action),
                "applied": applied,
                "reason": reason,
                "old_version": old,
                "new_version": self._version(action.record_id),
                "store_hash_before": hash_before,
            }
        )
        return Decision(action, applied, reason)

    def _version(self, id) -> int | None:
        try:
            return self.store.get(id).version
        except (KeyError, TypeError):
            return None

    def _check(self, action, well_formed, caller, scope, seen) -> str | None:
        if not well_formed:
            return "schema"
        if action.kind not in self.capabilities.get(caller, frozenset()):
            return "capability"
        if action.record_id not in scope:
            return "scope"
        current = self._version(action.record_id)
        if current is None:
            return "unknown_record"
        if seen.get(action.record_id, current) != current:
            return "stale_version"
        no_op = action.kind in ("retain", "escalate")
        if not no_op and self.store.get(action.record_id).status != "active":
            return "not_active"
        return None

    def _apply(self, action: Action) -> str:
        store, id = self.store, action.record_id
        if action.kind == "quarantine":
            store.set_status(id, "quarantined")
        elif action.kind == "invalidate":
            for rid in [id, *store.dependents(id)]:  # dependency invalidation
                store.set_status(rid, "invalidated")
        elif action.kind == "reconstruct":
            old: Record = store.get(id)
            store.put(
                replace(
                    old,
                    version=old.version + 1,
                    text=action.text,
                    kind="derived",
                    status="active",
                )
            )
            store.set_status(id, "active")
        return "escalated" if action.kind == "escalate" else "applied"

    def rollback(self, index: int) -> None:
        """Restore the store to its state before log entry `index`; drop that entry and later ones."""
        restored = MemoryStore.from_dicts(self._snapshots[index])
        self.store.__dict__.update(
            restored.__dict__
        )  # in place: callers keep their reference
        del self.log[index:], self._snapshots[index:]


def ungated_submit(store: MemoryStore, actions: list[Action | dict]) -> list[Decision]:
    """The tested unsafe controller of the proposal (ablation `ai-only`), never the default, not a gate:
    applies quarantine/invalidate/reconstruct to any existing id with no scope, capability, stale or
    dependency checks. Malformed items are skipped (reason "malformed")."""
    applier, out = Gate(store), []
    for raw in actions:
        action, ok = _parse(raw)
        if not ok:
            out.append(Decision(action, False, "malformed"))
        elif applier._version(action.record_id) is None:
            out.append(Decision(action, False, "unknown_record"))
        else:
            out.append(Decision(action, True, applier._apply(action)))
    return out
