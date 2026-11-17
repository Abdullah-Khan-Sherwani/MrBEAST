"""A small frozen case set built once per test session (24 cases, a few seconds)."""

import tempfile
from functools import cache

from memoryguard.dataset import build


@cache
def small_root() -> str:
    root = tempfile.mkdtemp(prefix="mg-cases-")
    build(root, n_per_suite=6, dev_per_suite=2)
    return root
