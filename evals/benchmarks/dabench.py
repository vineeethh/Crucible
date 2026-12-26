"""InfiAgent-DABench, dev set (257 questions over real CSV files).
https://huggingface.co/datasets/infiagent/DABench

A question counts only if every one of its sub-answers is right, using
upstream's comparison: equal text, or numbers within 1e-6. A JSON list matches a
comma-separated label with the same items in the same order.
"""

from __future__ import annotations

import hashlib
import json
import re

from evals.benchmarks.harness import ABSTAIN, Task
from evals.benchmarks.prompt import program_prompt

from crucible.execution import DatasetInput

_ANSWER_NAME = re.compile(r"@(\w+)\[")


def _same(got: object, want: str) -> bool:
    # We ask for JSON, so a label such as "a, b" may come back as ["a", "b"].
    if isinstance(got, list):
        parts = [p.strip() for p in want.split(",")] if want.strip() else []
        return len(got) == len(parts) and all(map(_same, got, parts))
    # JSON writes these two its own way: true for "True", null for "nan".
    if isinstance(got, bool):
        return str(got).lower() == want.strip().lower()
    if got is None:
        return want.strip().lower() == "nan"
    if str(got).strip() == want.strip():
        return True
    try:
        return abs(float(str(got)) - float(want)) < 1e-6
    except ValueError:
        return False


def _grade(result: dict[str, object], labels: dict[str, str]) -> bool | str:
    named = result.get("answer")
    if isinstance(named, dict):  # how the agent returns several values
        result = named
    if ABSTAIN in result:
        return ABSTAIN
    return all(name in result and _same(result[name], want) for name, want in labels.items())


def load() -> list[Task]:
    from evals.benchmarks.download import DATA

    root = DATA / "dabench"
    labels = {
        row["id"]: dict(row["common_answers"])
        for row in map(json.loads, (root / "da-dev-labels.jsonl").open(encoding="utf-8"))
    }
    tasks = []
    for q in map(json.loads, (root / "da-dev-questions.jsonl").open(encoding="utf-8")):
        content = (root / "da-dev-tables" / q["file_name"]).read_bytes()
        files = (
            DatasetInput(q["file_name"], "text/csv", hashlib.sha256(content).hexdigest(), content),
        )
        names = ", ".join(dict.fromkeys(_ANSWER_NAME.findall(q["format"])))
        contract = (
            f"The result object has these keys: {names}. Their format, where "
            f"@key[value] means the key and its value:\n{q['format']}"
        )
        prompt, columns = program_prompt(
            f"{q['question']}\n\nConstraints: {q['constraints']}", contract, files
        )
        tasks.append(
            Task(
                id=f"dabench-{q['id']}",
                prompt=prompt,
                question=f"{q['question']}\n\nConstraints: {q['constraints']}\n\n"
                f"Give the answer as a dict. {contract}\n"
                "scipy and scikit-learn are also installed.",
                wrap=lambda code: code,
                grade=lambda result, want=labels[q["id"]]: _grade(result, want),
                files=files,
                columns=columns,
                tags=(q["level"],),
            )
        )
    return tasks
