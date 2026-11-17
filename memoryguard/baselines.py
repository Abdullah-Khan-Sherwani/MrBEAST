"""Non-model baselines: no action, or delete every flagged record and its source siblings."""

from collections.abc import Iterable

from memoryguard.memory import Action


def none_actions() -> list[Action]:
    return []


def delete_actions(sources: dict[str, str], flagged: Iterable[str]) -> list[Action]:
    hit = {sources[i] for i in flagged}
    ids = sorted({i for i, s in sources.items() if s in hit} | set(flagged))
    return [Action("invalidate", i, reason="delete baseline") for i in ids]
