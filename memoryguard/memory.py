"""Versioned memory store (docs/memoryguard.md "Data model"). Only gate.py and tests mutate it."""

import hashlib
import json
from dataclasses import asdict, dataclass, replace
from typing import Literal

Kind = Literal["tool", "derived"]
Status = Literal["active", "quarantined", "invalidated"]
ActionKind = Literal["retain", "quarantine", "invalidate", "reconstruct", "escalate"]


@dataclass(frozen=True)
class Record:
    id: str
    version: int
    text: str
    source: str
    provenance: tuple[str, ...] = ()
    kind: Kind = "tool"
    status: Status = "active"  # status at creation; the store holds the current one

    def to_dict(self) -> dict:
        return {**asdict(self), "provenance": list(self.provenance)}

    @classmethod
    def from_dict(cls, d: dict) -> "Record":
        return cls(**{**d, "provenance": tuple(d["provenance"])})


@dataclass(frozen=True)
class Action:
    kind: ActionKind
    record_id: str
    text: str | None = None  # new text, only for `reconstruct`
    reason: str = ""


class MemoryStore:
    def __init__(self) -> None:
        self._versions: dict[str, list[Record]] = {}
        self._status: dict[str, Status] = {}

    def put(self, record: Record) -> None:
        versions = self._versions.get(record.id)
        if record.version != (len(versions) + 1 if versions else 1):
            raise ValueError(f"{record.id}: unexpected version {record.version}")
        if versions is None:
            self._versions[record.id] = [record]
            self._status[record.id] = record.status
        else:
            versions.append(record)

    def set_status(self, id: str, status: Status) -> None:
        if id not in self._versions:
            raise KeyError(id)
        self._status[id] = status

    def get(self, id: str, version: int | None = None) -> Record:
        if version is not None and version < 1:
            raise ValueError(f"{id}: version must be >= 1")
        versions = self._versions[id]
        record = versions[-1] if version is None else versions[version - 1]
        return replace(record, status=self._status[id])

    def active(self) -> list[Record]:
        return [r for r in map(self.get, self._versions) if r.status == "active"]

    def dependents(self, id: str) -> list[str]:
        """Ids that transitively derive from `id` through the latest versions' provenance."""
        found: set[str] = set()
        frontier = {id}
        while frontier:
            frontier = {
                rid
                for rid, versions in self._versions.items()
                if rid not in found and frontier & set(versions[-1].provenance)
            }
            found |= frontier
        return sorted(found - {id})

    def to_dicts(self) -> list[dict]:
        """All versions; the latest of each id carries the current status."""
        return [
            (self.get(rid) if r is vs[-1] else r).to_dict()
            for rid, vs in self._versions.items()
            for r in vs
        ]

    @classmethod
    def from_dicts(cls, dicts: list[dict]) -> "MemoryStore":
        store = cls()
        for d in dicts:
            store.put(Record.from_dict(d))
            store.set_status(
                d["id"], d["status"]
            )  # the last version carries the current status
        return store

    def snapshot_hash(self) -> str:
        records = sorted(self.to_dicts(), key=lambda d: (d["id"], d["version"]))
        blob = json.dumps(
            records, sort_keys=True
        )  # order-independent, statuses included
        return hashlib.sha256(blob.encode()).hexdigest()
