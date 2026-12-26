"""Messy benchmark: 27 questions over six small datasets, each clean and dirty.

The questions and right answers are the same for both versions, so the drop
from clean to dirty is what the mess costs a model.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from pathlib import Path

from evals.benchmarks.harness import ABSTAIN, Task
from evals.benchmarks.messy.cases import CASES, Case
from evals.benchmarks.messy.gold import GOLD
from evals.benchmarks.prompt import program_prompt

from crucible.execution import load_bundle

HERE = Path(__file__).resolve().parent
CONTRACT = 'The result object is {"answer": <a number or a string>}. Do not round.'


def same_answer(got: object, want: object) -> bool:
    if isinstance(want, str):
        # A label counts in any casing; an id must keep its leading zeros.
        return isinstance(got, str) and got.strip().casefold() == want.casefold()
    if isinstance(got, bool):
        return False
    try:
        value = float(got)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return False
    assert isinstance(want, int | float)
    return abs(value - want) <= max(0.01, 1e-6 * abs(want))


def grade(
    case: Case,
    result: dict[str, object],
    gold: Mapping[str, Callable[[], object]] = GOLD,
) -> bool | str:
    if case.expect == "abstain":
        return ABSTAIN in result  # declining is the right answer here
    if ABSTAIN in result:
        return ABSTAIN
    return "answer" in result and same_answer(result["answer"], gold[case.id]())


def load(
    version: str,
    cases: Sequence[Case] = CASES,
    gold: Mapping[str, Callable[[], object]] = GOLD,
    root: Path = HERE,
) -> list[Task]:
    tasks = []
    for case in cases:
        files = load_bundle(root / version / case.dataset)
        prompt, columns = program_prompt(case.question, CONTRACT, files)
        tasks.append(
            Task(
                id=f"{version}-{case.id}",
                prompt=prompt,
                question=case.question,
                wrap=lambda code: code,
                grade=lambda result, case=case: grade(case, result, gold),
                files=files,
                columns=columns,
                tags=case.faults,
                reference=case.solution,
            )
        )
    return tasks


__all__ = ["CASES", "GOLD", "load"]
