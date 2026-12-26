"""Second held-out messy benchmark: see build.py for its purpose and rules."""

from __future__ import annotations

from pathlib import Path

from evals.benchmarks import messy
from evals.benchmarks.harness import Task
from evals.benchmarks.holdout2.cases import CASES
from evals.benchmarks.holdout2.gold import GOLD


def load() -> list[Task]:
    return messy.load("dirty", CASES, GOLD, Path(__file__).resolve().parent)
