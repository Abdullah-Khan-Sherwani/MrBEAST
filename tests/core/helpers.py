"""Shared helpers for core tests."""

from memoryguard.memory import Record


def rec(
    id: str, version: int = 1, provenance: tuple[str, ...] = (), text: str = "t"
) -> Record:
    return Record(
        id, version, text, "src", provenance, "derived" if provenance else "tool"
    )
