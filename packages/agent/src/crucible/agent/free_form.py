"""Free-form analysis: the model plans in words and writes any program it needs.

The fixed menu in schemas.Operation is easy to check but refuses every question
that needs two steps. Here the plan is a list of plain-language steps and the
program is unrestricted (the sandbox is the boundary, as before). What the menu
gave up in checking is replaced by `check_result`: chiefly, a program may not
silently lose values it failed to read.
"""

from __future__ import annotations

import math
import re
from collections.abc import Sequence
from itertools import groupby
from pathlib import Path
from typing import Any

from crucible.agent.prompts import _samples_block
from crucible.agent.schemas import AnalysisPlan, AnswerKind, Operation, PlanStep
from crucible.agent.state import ColumnView, FileManifest

PROMPT_VERSION = "free-form@6"
TOOLKIT = Path(__file__).with_name("toolkit.py").read_text(encoding="utf-8")
TOOLKIT_LINES = TOOLKIT.count("\n")


def program_source(code: str) -> str:
    """The program that runs: the cleaning toolkit, then the model's code."""
    return TOOLKIT + code


_PLANNER = """You plan the analysis of tabular data files. Another step writes the code.

You see how values are written, not the values: in a format such as `₹9,999.9`, 9 stands for \
digits; A, a and Aa stand for hidden words, and any other word or unit is shown as it is \
(`9k` is a number of thousands). Never use a format as if it were a value. The notes were computed from the whole file.

Think about what the question needs, including the cleaning it depends on: repeated rows if the \
question mentions them, labels spelled several ways, text that holds numbers or dates, missing \
values, codes that stand for "unknown", and keys that must match between files.

Decline when the files cannot answer: the thing asked about is not recorded in any column, or the \
question fits two or more columns with different meanings and nothing says which. Do not \
substitute a similar column. Do not decline because the data is messy or needs several steps. If \
the question says what to assume or how to define something, follow it, even if you would choose \
otherwise.

Reply with one JSON object and nothing else:
  "decline": null, or one sentence saying why the files cannot answer
  "steps": the steps, each a short sentence naming the exact columns
  "columns": the exact names of the columns read from the files, without the file name and without \
columns the steps create
  "order_matters": true only if the answer legitimately depends on the order of the rows, \
including a random split or a model trained on rows in order
  "answer_names": if the question says under which names (keys) to give the result, those names \
exactly as written; otherwise []"""

_CODER = """You write the Python program that carries out a plan on data files.

These helpers are already defined; use them instead of your own parsing:
  load(name=None)     a file as a DataFrame. Cells are trimmed, missing cells (also N/A, -) are \
NaN. A column is numeric only if all its values are plain numbers; everything else is text.
  number(col)         text to numbers: "₹1,200.50", "1,234.5 kWh", "85%"; "(300)" becomes -300
  number(col, units={"kg": 1000, "g": 1, "": 1})   when a column mixes units: each value is \
multiplied by the factor of its unit ("" is no unit)
  duration(col)       "1h 20m", "90 min", "01:20" to minutes
  date(col, day_first=None)   text to dates, also when formats are mixed; give day_first only if \
it is known
  yes_no(col)         Yes/Y/TRUE/1 and No/N/FALSE/0 to 1.0 and 0.0
  tidy(col)           one spelling per label; use before grouping, nunique or picking a top label
  match(col, "x")     True where a label equals "x", ignoring case and spaces
  is_in(col, other)   True where a key also occurs in another column
  join(left, right, left_on, right_on, how="inner")
  answer(value, columns=["a", "b"])   give the final answer and stop
  decline(reason)     stop, because the data cannot give an answer
pandas is imported as pd and numpy as np; scipy and scikit-learn are installed too. No other file \
may be read or written.

Rules:
- Values a helper cannot read become NaN and are counted, and an answer with unread values is \
rejected. If the format notes show a form the helper does not cover (such as `9/9` or `9 of 9`), \
convert that form yourself first, with the string methods of the column.
- Never use errors="coerce" or a broad try/except to get past values you did not expect.
- Drop repeated rows, with drop_duplicates() straight after load(), only if the question says that \
rows are repeated or duplicated. Otherwise keep them.
- A format such as `Aa` or `9/9` is a description. Never compare a column with it.
- Codes for "unknown" must be removed before computing.
- Follow every method, filter, seed and rounding the question states, and add no cleaning step it \
does not need.
- If the question names the values to give, answer with a dict that has exactly those names, also \
when there is only one.
- Do not round unless asked. Finish by calling answer() exactly once."""

_CODE_REPLY = """

Reply with one JSON object and nothing else:
  "source": the complete Python program, as one string, without the helpers
  "explanation": one short sentence on what it computes"""


def describe_files(profile: Sequence[ColumnView]) -> str:
    parts = []
    for file, group in groupby(profile, key=lambda c: c.file):
        columns = list(group)
        first = columns[0]
        title = (
            f'File "{file}", opened with load("{file}")' if file else "The file, opened with load()"
        )
        if first.file_note:
            title += f" ({first.file_note})"
        lines = [title + ":"]
        for c in columns:
            kind = "text" if c.dtype.lower().startswith(("str", "utf")) else c.dtype
            lines.append(f"- {c.name.strip()}: {kind}" + (f"; {c.note}" if c.note else ""))
        samples = _samples_block(columns)
        parts.append("\n".join(lines) + samples)
    return "\n\n".join(parts)


def _task(question: str, profile: Sequence[ColumnView]) -> str:
    return f"\n\n{describe_files(profile)}\n\nQuestion: {question}"


def render_planner(question: str, profile: Sequence[ColumnView]) -> str:
    return _PLANNER + _task(question, profile)


def _plan_text(plan: AnalysisPlan) -> str:
    text = "\n".join(f"{i}. {step}" for i, step in enumerate(plan.approach, 1))
    if plan.answer_names:
        keys = ", ".join(f'"{n}"' for n in plan.answer_names)
        text += (
            f"\n\nGive answer() a dict with exactly these keys: {keys}. Put each value directly "
            "under its key, not inside another dict, rounded and written as the question says."
        )
    return text


def render_coder(plan: AnalysisPlan, profile: Sequence[ColumnView]) -> str:
    return f"{_CODER}{_task(plan.question, profile)}\n\nPlan:\n{_plan_text(plan)}{_CODE_REPLY}"


def render_repair(
    plan: AnalysisPlan, profile: Sequence[ColumnView], prior_code: str, error: str
) -> str:
    return (
        f"{_CODER}{_task(plan.question, profile)}\n\nPlan:\n{_plan_text(plan)}\n\n"
        f"This program did not work:\n{prior_code}\n\nProblem:\n{error}\n\n"
        "Fix the cause. Do not hide the problem by dropping or ignoring values, unless they "
        f"really carry no information.{_CODE_REPLY}"
    )


def render_direct(question: str, profile: Sequence[ColumnView]) -> str:
    """Solve the question without the first solution's plan or program."""
    return (
        f"{_CODER}{_task(question, profile)}\n\n"
        f"Work out the steps yourself, then write the program.{_CODE_REPLY}"
    )


def with_known_columns(plan: AnalysisPlan, profile: Sequence[ColumnView]) -> AnalysisPlan:
    """The plan with its column list reduced to columns that exist. A planner also
    lists columns its steps will create, or writes "orders.customer"; neither
    makes the plan wrong. If no listed column exists, the plan is returned as it
    is, for the caller to refuse."""
    if plan.operation is not Operation.CUSTOM:
        return plan
    known = {c.name for c in profile} | {c.name.strip() for c in profile}
    qualified = {
        f"{file}.{c.name.strip()}": c.name.strip()
        for c in profile
        if c.file
        for file in (c.file, Path(c.file).stem)
    }
    found = [c if c in known else qualified.get(c) for c in plan.referenced_columns]
    kept = list(dict.fromkeys(c for c in found if c is not None))
    if not kept:
        return plan
    step = plan.steps[0].model_copy(update={"referenced_columns": kept})
    return plan.model_copy(update={"steps": [step]})


def _in_question(name: object, question: str) -> bool:
    return (
        isinstance(name, str)
        and name.strip() != ""
        and re.search(rf"(?<!\w){re.escape(name)}(?!\w)", question) is not None
    )


def fit_names(value: object, plan: AnalysisPlan) -> object:
    """The same answer under the names the question asked for: a bare value gets
    its one name, and {"mean": {"value": 3}} becomes {"mean": 3} if the question
    itself uses the word "value". Any other inner name may be a finding, such as
    a group label, and stays. Values are never changed."""
    names = plan.answer_names
    if not names:
        return value
    if not isinstance(value, dict):
        return {names[0]: value} if len(names) == 1 else value
    if not set(names) <= set(value):
        return value
    fitted = dict(value)
    for name in names:
        inner = fitted[name]
        if isinstance(inner, dict) and len(inner) == 1:
            [(key, only)] = inner.items()
            if _in_question(key, plan.question):
                fitted[name] = only
    return fitted


def missing_names(value: object, plan: AnalysisPlan) -> list[str]:
    fitted = fit_names(value, plan)
    return [n for n in plan.answer_names if not isinstance(fitted, dict) or n not in fitted]


def plan_from_reply(data: dict[str, Any], question: str) -> AnalysisPlan:
    """The reply as an AnalysisPlan with one CUSTOM step. Raises ValueError if it
    does not have the agreed shape."""
    decline = data.get("decline")
    if decline:
        return AnalysisPlan(
            steps=[PlanStep(operation=Operation.ABSTAIN)],
            answer_kind=AnswerKind.ABSTAIN,
            rationale=str(decline)[:500],
            question=question,
        )
    steps, columns = data.get("steps"), data.get("columns") or []
    names = data.get("answer_names")
    named = [n for n in names if _in_question(n, question)] if isinstance(names, list) else []
    if not isinstance(steps, list) or not steps or not isinstance(columns, list):
        raise ValueError("the plan needs a list of steps and a list of columns")
    return AnalysisPlan(
        steps=[PlanStep(operation=Operation.CUSTOM, referenced_columns=[str(c) for c in columns])],
        answer_kind=AnswerKind.VALUE,
        rationale="; ".join(str(s) for s in steps)[:1000],
        approach=[str(s)[:400] for s in steps[:12]],
        order_matters=data.get("order_matters") is True,
        answer_names=list(dict.fromkeys(named))[:50],
        question=question,
    )


def check_result(
    result: dict[str, object], manifest: Sequence[FileManifest]
) -> tuple[list[str], list[str]]:
    """`(faults, doubts)`. A fault must be fixed or the answer is withheld. A
    doubt is worth one more look, but may turn out to be how things are."""
    faults: list[str] = []
    doubts: list[str] = []
    losses = result.get("data_loss")
    for loss in losses if isinstance(losses, list) else []:
        if isinstance(loss, dict):
            raw = loss.get("shapes")
            units = loss.get("units")
            shapes = ", ".join(f"`{s}`" for s in raw) if isinstance(raw, list) else "unknown"
            faults.append(
                f"{loss.get('lost')} of {loss.get('of')} values in {loss.get('column')!r} could not "
                f"be read and were dropped; they are written as {shapes}. "
                + (
                    "The column mixes units; pass units={...} with a factor for each. "
                    if units
                    else ""
                )
                + (
                    "Whether the day or the month comes first is not certain from this column; if "
                    "another column or the question settles it, pass day_first=True or False. "
                    if loss.get("order")
                    else ""
                )
                + "Convert that form "
                "explicitly. Only if it carries no information, pass ignore=[<the form>] to the "
                "helper"
            )
    missed = result.get("no_match")
    for column in missed if isinstance(missed, list) else []:
        doubts.append(
            f"a label looked for in {column!r} matched no row; check the wording and column"
        )
    joined, sizes = result.get("joined_rows"), [f.row_count for f in manifest]
    if isinstance(joined, int) and sizes:
        if joined == 0:
            faults.append("the join matched no rows; check which columns link the files")
        elif joined > max(sizes):
            doubts.append(
                f"the join gave {joined} rows, more than the largest file ({max(sizes)}); "
                "a key may repeat"
            )
    if result.get("value") == 0 and result.get("value") is not False:
        doubts.append(
            "the answer is 0; check that each condition can match how the values are written"
        )
    value = result.get("value")
    if isinstance(value, dict):
        empty = [str(k) for k, v in value.items() if _has_no_number(v)]
        if empty:
            doubts.append(
                f"no value was found for {', '.join(empty)}; missing cells may have reached a "
                "function that does not skip them"
            )
    if result.get("declined") is None and _has_no_number(value):
        faults.append("the answer is empty or not a finite number")
    return faults, doubts


_MANY = 0.05


def left_out(result: dict[str, object]) -> tuple[list[str], list[str]]:
    """`(all, serious)`: values the program chose to ignore. Many values with
    digits in them are seldom empty of information, so that is not its call."""
    notes, serious = [], []
    ignored = result.get("ignored")
    for item in ignored if isinstance(ignored, list) else []:
        shapes = ", ".join(f"`{s}`" for s in item["shapes"])
        note = (
            f"{item['left_out']} of {item['of']} values in {item['column']!r} were left out; "
            f"they are written as {shapes}"
        )
        notes.append(note)
        if item["with_digits"] > _MANY * item["of"]:
            serious.append(note)
    return notes, serious


_RANDOM = re.compile(
    r"\b(?:train_test_split|random_state|default_rng|KFold)\b|\brandom\.|\.sample\("
)


def draws_rows(source: str) -> bool:
    """True if the program splits or samples rows. A seed fixes which positions
    are drawn, so reordering the rows changes a correct answer."""
    return _RANDOM.search(source) is not None


def same_answer(a: object, b: object) -> bool:
    """Whether two programs mean the same answer. Names given to values, letter
    case and the number of decimals shown are style, not substance."""
    if isinstance(a, dict) and isinstance(b, dict):
        if set(a) == set(b):
            return all(same_answer(a[k], b[k]) for k in a)
        return same_answer(list(a.values()), list(b.values()))
    if isinstance(a, dict) and len(a) == 1:
        return same_answer(next(iter(a.values())), b)
    if isinstance(b, dict) and len(b) == 1:
        return same_answer(a, next(iter(b.values())))
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and (
            all(map(same_answer, a, b))
            or all(map(same_answer, sorted(a, key=repr), sorted(b, key=repr)))
        )
    if isinstance(a, bool) or isinstance(b, bool):
        return a is b
    if isinstance(a, int | float) and isinstance(b, int | float):
        places = min(_decimals(a), _decimals(b))
        rounding = 0.5 * 10**-places if places else 0.0
        return abs(a - b) <= max(rounding, 1e-6 * abs(b)) + 1e-12
    if isinstance(a, str) and isinstance(b, str):
        return a.split() == b.split() or a.casefold().split() == b.casefold().split()
    return a == b


def _decimals(value: float) -> int:
    text = repr(float(value))
    if "e" in text or float(value).is_integer():
        return 0
    return len(text.partition(".")[2])


def _has_no_number(value: object) -> bool:
    if isinstance(value, float):
        return not math.isfinite(value)
    return value is None or value == ""
