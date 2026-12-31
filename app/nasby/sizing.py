"""Automatic: what fits this NAS, by its processor and memory. Looked up each time it's asked, so a new processor or more
memory counts from the next start. What somebody chose goes before it (tasks.cpu_in_force, files_now). The containers'
memory ceilings are worked out outside, in scripts/upgrade-env.sh."""
from __future__ import annotations

import os

from . import config

GB = 1024 ** 3


def _memory() -> int:
    from . import tasks                                   # (tasks asks here too)
    return tasks._mem_total() or 8 * GB                   # can't be read (a Mac): a usual NAS


def cpu() -> int:
    """The share of the processor background work may use, in percent: a small NAS keeps some of it for the pages."""
    cores = os.cpu_count() or 1
    return 50 if cores <= 2 else 75 if cores <= 4 else 100


def files() -> int:
    """How many files are read at once: by the cores in use, and about 2.4 GB of memory for each."""
    return max(1, min(8, (os.cpu_count() or 1) * cpu() // 100, int(_memory() / GB / 2.4)))


def files_now() -> int:
    return config.EXTRACT_WORKERS or files()


def model_rest() -> int:
    """Seconds a photo or meaning model stays loaded unused."""
    return 120 if _memory() < 6 * GB else 600
