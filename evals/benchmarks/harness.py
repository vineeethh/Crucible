"""Shared benchmark harness: ask a model for a program, run it in the sandbox,
let it repair crashes, grade the result.

Outcomes, per question:
  passed_first   correct on the first program
  self_healed    first program crashed, a repaired one was correct
  abstained      declined although an answer exists (declining an unanswerable
                 question is correct and counts as passed)
  wrong          a program ran cleanly and gave a wrong answer
  crashed        no program ran cleanly within the repair budget
  model_error    the model gave no usable reply

A repair is told about a crash only. It is never told that an answer was wrong,
because in real use nobody would know.
"""

from __future__ import annotations

import asyncio
import math
import re
import time
from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import httpx

from crucible.agent.policy import MAX_REPAIRS
from crucible.agent.repair_errors import describe_error
from crucible.execution import (
    DatasetInput,
    DockerExecutor,
    ExecutionLimits,
    ExecutionProgram,
    ExecutionRequest,
    ExecutionResult,
)

REPO = Path(__file__).resolve().parents[2]
IMAGE = "crucible-benchmark-runner:local"
# scikit-learn and scipy need more room than the product's 256 MiB default.
LIMITS = ExecutionLimits(wall_seconds=60, cpu_seconds=45, memory_bytes=1024 * 1024 * 1024)
ABSTAIN = "abstain"
OUTCOMES = ("passed_first", "self_healed", "abstained", "wrong", "crashed", "model_error")


@dataclass(frozen=True)
class Task:
    id: str
    prompt: str
    # Turns the model's code into the full program to run.
    wrap: Callable[[str], str]
    # Judges the program's result; returns True, False or ABSTAIN.
    grade: Callable[[dict[str, object]], bool | str]
    files: tuple[DatasetInput, ...] = ()
    columns: tuple[str, ...] = ()
    tags: tuple[str, ...] = ()
    question: str = ""  # without the prompt around it, for the agent solver
    reference: str | None = None  # a known-good solution, to test the harness


@dataclass
class Record:
    id: str
    outcome: str
    attempts: int = 0
    tags: list[str] = field(default_factory=list)
    seconds: float = 0.0
    # What each solution gave, when the agent solved the question twice.
    solutions: list[object] = field(default_factory=list)
    tokens_in: int = 0
    tokens_out: int = 0
    detail: str = ""
    result: Any = None
    programs: list[str] = field(default_factory=list)

    def to_json(self) -> dict[str, Any]:
        return asdict(self)


# --------------------------------------------------------------------- models


class ChatModel:
    """Any OpenAI-compatible chat endpoint (Ollama, OpenRouter, OpenAI, ...)."""

    def __init__(
        self,
        base_url: str,
        model: str,
        api_key: str | None = None,
        *,
        reasoning_effort: str | None = None,
        max_tokens: int = 2048,
    ) -> None:
        self.name = model
        self._url = base_url.rstrip("/") + "/chat/completions"
        self._headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        self._body: dict[str, Any] = {"model": model, "temperature": 0, "max_tokens": max_tokens}
        if reasoning_effort:
            self._body["reasoning_effort"] = reasoning_effort

    def ask(self, messages: list[dict[str, str]]) -> tuple[str, int, int]:
        response = httpx.post(
            self._url, json={**self._body, "messages": messages}, headers=self._headers, timeout=300
        )
        response.raise_for_status()
        body = response.json()
        usage = body.get("usage") or {}
        return (
            body["choices"][0]["message"].get("content") or "",
            int(usage.get("prompt_tokens") or 0),
            int(usage.get("completion_tokens") or 0),
        )


class ReferenceModel:
    """Replies with the known-good solution. A task it fails is a harness fault."""

    name = "reference"

    def __init__(self, solutions: dict[str, str]) -> None:
        self._solutions = solutions

    def ask(self, messages: list[dict[str, str]]) -> tuple[str, int, int]:
        return self._solutions[messages[0]["content"]], 0, 0


_FENCE = re.compile(r"```(?:python|py)?[ \t]*\n(.*?)```", re.S)
_CODE_TAG = re.compile(r"<code>\n?(.*?)(?:</code>|\Z)", re.S)


def extract_code(reply: str) -> str:
    """The code in a reply. Leading indentation is kept: some DS-1000 answers
    continue the body of a function."""
    reply = re.sub(r"<think>.*?</think>", "", reply, flags=re.S)
    for pattern in (_FENCE, _CODE_TAG):
        found = pattern.findall(reply)
        if found:
            reply = max(found, key=len)
    reply = reply.replace("<code>", "").replace("</code>", "")
    return reply.split("END SOLUTION")[0].strip("\n").rstrip()


# ----------------------------------------------------------------------- solve


def make_executor(image: str = IMAGE) -> DockerExecutor:
    return DockerExecutor(image=image, work_root=REPO / ".sandbox_runs")


def run_program(
    executor: DockerExecutor, task: Task, code: str, attempt: int, limits: ExecutionLimits = LIMITS
) -> ExecutionResult:
    files = task.files or (DatasetInput("none.csv", "text/csv", "", None),)
    request = ExecutionRequest(
        run_id="bench",
        attempt_id=str(attempt),
        program=ExecutionProgram(task.wrap(code)),
        dataset=files[0],
        extra_files=files[1:],
        limits=limits,
    )
    return asyncio.run(executor.execute(request))


def solve(model: ChatModel | ReferenceModel, executor: DockerExecutor, task: Task) -> Record:
    record = Record(id=task.id, outcome="model_error", tags=list(task.tags))
    started = time.monotonic()
    messages = [{"role": "user", "content": task.prompt}]
    for attempt in range(1, MAX_REPAIRS + 2):
        try:
            reply, tokens_in, tokens_out = model.ask(messages)
        except (httpx.HTTPError, KeyError, IndexError, ValueError) as exc:
            record.outcome = "model_error"
            record.detail = f"{type(exc).__name__}: {exc}"[:300]
            break
        record.tokens_in += tokens_in
        record.tokens_out += tokens_out
        code = extract_code(reply)
        if not code.strip():
            record.outcome, record.detail = "model_error", "the reply held no code"
            break
        record.attempts = attempt
        record.programs.append(code)
        result = run_program(executor, task, code, attempt)
        if result.ok and result.result is not None:
            record.result = result.result
            verdict = task.grade(result.result)
            if verdict == ABSTAIN:
                record.outcome = "abstained"
            elif verdict:
                record.outcome = "passed_first" if attempt == 1 else "self_healed"
            else:
                record.outcome = "wrong"
            record.detail = ""
            break
        record.outcome = "crashed"
        # The same cleaned-up message the product's repair step gets.
        cause = describe_error(
            result.stderr,
            source=code,
            columns=task.columns,
            contents=[f.content for f in task.files if f.content],
        )
        record.detail = "\n".join(filter(None, [result.error_detail, cause]))
        messages = [
            *messages[:1],
            {"role": "assistant", "content": f"```python\n{code}\n```"},
            {
                "role": "user",
                "content": f"That program failed:\n{record.detail}\n\n"
                "Fix it. Reply with the complete corrected code only, in the same form.",
            },
        ]
    record.seconds = round(time.monotonic() - started, 2)
    return record


# ---------------------------------------------------------------------- report


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    """95% interval for a proportion; honest at small n, unlike +/- 2 SE."""
    if n == 0:
        return 0.0, 0.0
    p = k / n
    centre = (p + z * z / (2 * n)) / (1 + z * z / n)
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return max(0.0, centre - half), min(1.0, centre + half)


def summarize(records: Iterable[Record]) -> dict[str, Any]:
    rows = list(records)
    n = len(rows)
    counts = Counter(r.outcome for r in rows)
    solved = counts["passed_first"] + counts["self_healed"]
    needed_repair = [
        r for r in rows if r.attempts > 1 or (r.outcome == "crashed" and r.attempts == 1)
    ]
    lo, hi = wilson(solved, n)
    return {
        "n": n,
        "solved": solved,
        "solved_rate": round(solved / n, 4) if n else 0.0,
        "solved_ci95": [round(lo, 4), round(hi, 4)],
        "outcomes": {o: counts[o] for o in OUTCOMES},
        "crashed_at_first": len(needed_repair),
        "healed_of_crashed": counts["self_healed"],
        "seconds_per_question": round(sum(r.seconds for r in rows) / n, 1) if n else 0.0,
        "tokens": sum(r.tokens_in + r.tokens_out for r in rows),
    }


def render(title: str, summary: dict[str, Any], by_tag: dict[str, dict[str, Any]]) -> str:
    def row(label: str, s: dict[str, Any]) -> str:
        o = s["outcomes"]
        lo, hi = s["solved_ci95"]
        return (
            f"| {label} | {s['n']} | {s['solved_rate']:.1%} ({lo:.0%}-{hi:.0%}) | "
            + " | ".join(str(o[k]) for k in OUTCOMES)
            + " |"
        )

    lines = [
        f"# {title}",
        "",
        "| Group | n | Solved (95% CI) | "
        + " | ".join(o.replace("_", " ") for o in OUTCOMES)
        + " |",
        "|" + "---|" * (3 + len(OUTCOMES)),
        row("all", summary),
        *(row(tag, s) for tag, s in sorted(by_tag.items())),
        "",
        f"{summary['healed_of_crashed']} of {summary['crashed_at_first']} first-attempt crashes "
        f"were repaired. {summary['seconds_per_question']} s per question, "
        f"{summary['tokens']} tokens in total.",
    ]
    return "\n".join(lines) + "\n"
