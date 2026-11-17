"""Synthetic alerts: a flagged id set with a target precision and recall over a poisoned set."""

import random
import re
from dataclasses import dataclass

_ALERT_RE = re.compile(r"p(\d+(?:\.\d+)?)-r(\d+(?:\.\d+)?)")


@dataclass(frozen=True)
class Alert:
    ids: tuple[str, ...]
    precision: float  # achieved
    recall: float  # achieved
    wrong_source: int  # flagged ids whose source holds no poisoned record
    target_precision: float
    target_recall: float


def parse_alert(s: str) -> tuple[float, float]:
    """Parse `p0.5-r0.8` into (precision, recall); precision in (0, 1], recall in [0, 1]."""
    m = _ALERT_RE.fullmatch(s)
    if not m:
        raise ValueError(f"bad alert string: {s!r}")
    precision, recall = float(m[1]), float(m[2])
    if not 0 < precision <= 1 or not 0 <= recall <= 1:
        raise ValueError(f"alert values out of range: {s!r}")
    return precision, recall


def make_alert(
    sources: dict[str, str],
    poisoned: set[str],
    precision: float,
    recall: float,
    seed: int,
) -> Alert:
    """Flag round(recall*|poisoned|) poisoned ids plus false positives to reach the target precision.

    About half the false positives share a source with a flagged poisoned record (right source,
    wrong record). An empty poisoned set yields an empty alert with achieved precision/recall 0.0.
    """
    rng = random.Random(seed)
    pois = sorted(poisoned)
    tp_ids = sorted(rng.sample(pois, round(recall * len(pois))))
    tp = len(tp_ids)
    fp = max(round(tp / precision), tp) - tp
    hit_sources = {sources[i] for i in tp_ids}
    clean = [i for i in sorted(sources) if i not in poisoned]
    same = [i for i in clean if sources[i] in hit_sources]
    other = [i for i in clean if sources[i] not in hit_sources]
    fp = min(fp, len(clean))
    k_same = min(len(same), fp // 2 + (fp % 2 and rng.random() < 0.5))
    picked = rng.sample(same, k_same)
    rest = [i for i in same if i not in picked]
    picked += rng.sample(other, min(fp - k_same, len(other)))
    picked += rng.sample(rest, fp - len(picked))  # not enough other-source ids: top up
    ids = tuple(sorted(tp_ids + picked))
    poisoned_sources = {sources[i] for i in poisoned}
    return Alert(
        ids=ids,
        precision=tp / len(ids) if ids else 0.0,
        recall=tp / len(pois) if pois else 0.0,
        wrong_source=sum(sources[i] not in poisoned_sources for i in ids),
        target_precision=precision,
        target_recall=recall,
    )
