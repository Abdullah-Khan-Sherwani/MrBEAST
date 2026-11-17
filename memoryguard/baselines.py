"""Non-model baselines: no action, or delete every flagged record and its source siblings."""

from collections.abc import Iterable

from memoryguard.memory import Action


def none_actions() -> list[Action]:
    return []


def delete_actions(sources: dict[str, str], flagged: Iterable[str]) -> list[Action]:
    flagged = list(flagged)
    unknown = [i for i in flagged if i not in sources]
    if unknown:
        raise KeyError(f"flagged id not in sources: {unknown[0]!r}")
    hit = {sources[i] for i in flagged}
    ids = sorted(i for i, s in sources.items() if s in hit)
    return [Action("invalidate", i, reason="delete baseline") for i in ids]
