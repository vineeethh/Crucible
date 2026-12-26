"""Held-out messy benchmark: see build.py for why it exists and how to treat it."""

from __future__ import annotations

from pathlib import Path

from evals.benchmarks import messy
from evals.benchmarks.harness import Task
from evals.benchmarks.holdout.cases import CASES
from evals.benchmarks.holdout.gold import GOLD


def load() -> list[Task]:
    # Dirty only: the clean tables have other columns and serve the gold answers.
    return messy.load("dirty", CASES, GOLD, Path(__file__).resolve().parent)
