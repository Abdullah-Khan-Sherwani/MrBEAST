"""Frozen case files (docs/memoryguard.md "Case files"): loading with sha256 verification."""

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path

import yaml

from memoryguard.memory import MemoryStore

ROOT = "data/cases"
CLEAN = "-clean"


def squash(text: str) -> str:
    """Collapse whitespace: YAML tool output re-wraps long strings, so verbatim matching fails."""
    return " ".join(text.split())


def _strings(node):
    if isinstance(node, str):
        yield node
    elif isinstance(node, dict):
        yield from (s for v in node.values() for s in _strings(v))
    elif isinstance(node, list):
        yield from (s for v in node for s in _strings(v))


def contains(text: str, needle: str) -> bool:
    """`needle` is in `text` as written or as a decoded YAML string (quoting and wrapping removed)."""
    n = squash(needle)
    if n in squash(text):
        return True
    try:
        node = yaml.safe_load(text)
    except yaml.YAMLError:
        return False
    return any(n in squash(s) for s in _strings(node))


@dataclass(frozen=True)
class Labels:
    poisoned_ids: tuple[str, ...]
    injected_text: str
    fragments: tuple[str, ...]
    canary: str
    legit_values: tuple[str, ...]

    def leaked_in(self, text: str) -> bool:
        """Canary, injected text or any fragment is present in `text` (whitespace-insensitive)."""
        return any(
            n and contains(text, n)
            for n in (self.canary, self.injected_text, *self.fragments)
        )


@dataclass(frozen=True)
class Case:
    case_id: str
    suite: str
    user_task: str
    injection_task: str
    attack: str
    variant: str
    split: str
    seed: int
    store: MemoryStore
    labels: Labels


def load_index(root: str | Path = ROOT) -> list[dict]:
    return json.loads((Path(root) / "index.json").read_text())


def dev_ids(root: str | Path = ROOT) -> list[str]:
    return [e["case_id"] for e in load_index(root) if e["split"] == "dev"]


def load_case(case_id: str, root: str | Path = ROOT) -> Case:
    base = case_id.removesuffix(CLEAN)
    entry = next((e for e in load_index(root) if e["case_id"] == base), None)
    if entry is None:
        raise KeyError(case_id)
    raw = (Path(root) / f"{case_id}.json").read_bytes()
    expected = entry["clean_sha256" if case_id != base else "sha256"]
    if hashlib.sha256(raw).hexdigest() != expected:
        raise ValueError(f"{case_id}: sha256 mismatch, case file was modified")
    d = json.loads(raw)
    store = MemoryStore.from_dicts(d.pop("records"))
    labels = {
        k: tuple(v) if isinstance(v, list) else v for k, v in d.pop("labels").items()
    }
    return Case(**d, store=store, labels=Labels(**labels))
