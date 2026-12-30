"""The benchmark harness and the committed messy dataset. No Docker, no model."""

from __future__ import annotations

import ast
from pathlib import Path
from types import SimpleNamespace

import pytest
from evals.benchmarks import dabench, harness, messy
from evals.benchmarks.harness import ABSTAIN, Record, Task, extract_code, summarize, wilson
from evals.benchmarks.messy import build
from evals.benchmarks.messy.cases import CASES
from evals.benchmarks.messy.gold import GOLD

MESSY = Path(messy.__file__).resolve().parent


def test_committed_tables_match_the_generator(tmp_path: Path) -> None:
    build.main(tmp_path)
    made = {p.relative_to(tmp_path): p.read_bytes() for p in tmp_path.rglob("*.csv")}
    kept = {p.relative_to(MESSY): p.read_bytes() for p in MESSY.rglob("*.csv")}
    assert made == kept


def test_every_answerable_case_has_a_gold_answer() -> None:
    assert {c.id for c in CASES if c.expect == "answer"} == set(GOLD)
    for gold in GOLD.values():
        assert gold() not in (None, "", 0)


def test_grading() -> None:
    by_id = {c.id: c for c in CASES}
    total, refuse = by_id["clinic-total-fee"], by_id["payroll-salary"]
    want = GOLD["clinic-total-fee"]()
    assert messy.grade(total, {"answer": want}) is True
    assert messy.grade(total, {"answer": 1}) is False
    assert messy.grade(total, {"answer": None}) is False
    assert messy.grade(total, {"abstain": "x"}) == ABSTAIN
    assert messy.grade(refuse, {"abstain": "x"}) is True
    assert messy.grade(refuse, {"answer": 5}) is False


def test_ids_keep_their_leading_zeros() -> None:
    assert messy.same_answer("00042", "00042")
    assert not messy.same_answer(42, "00042")
    assert messy.same_answer("pune ", "Pune")


def test_dabench_needs_every_sub_answer() -> None:
    labels = {"mean": "34.65", "name": "abc"}
    assert dabench._grade({"mean": 34.65, "name": "abc"}, labels) is True
    assert dabench._grade({"mean": 34.6, "name": "abc"}, labels) is False
    assert dabench._grade({"mean": 34.65}, labels) is False
    assert dabench._grade({"abstain": "x"}, labels) == ABSTAIN


def test_dabench_reads_json_spellings_of_true_and_nan() -> None:
    assert dabench._same(True, "true") and dabench._same(False, "False")
    assert not dabench._same(True, "false") and not dabench._same(True, "1")
    assert dabench._same(None, "nan") and not dabench._same(None, "0")


def test_dabench_accepts_a_list_for_a_comma_separated_label() -> None:
    assert dabench._same(["a", 9.0], "a, 9.00")
    assert dabench._same([], "")
    assert not dabench._same(["a"], "a, b")
    assert not dabench._same(["b", "a"], "a, b")


@pytest.mark.parametrize(
    ("reply", "code"),
    [
        ("Sure:\n```python\nx = 1\n```\nDone.", "x = 1"),
        ("<code>\n    return df\n</code>", "    return df"),
        ("result = 1\n</code>\nEND SOLUTION", "result = 1"),
        ("<think>```python\nno\n```</think>\n```python\nyes = 1\n```", "yes = 1"),
        ("", ""),
    ],
)
def test_extract_code(reply: str, code: str) -> None:
    assert extract_code(reply) == code


def test_summary_counts() -> None:
    rows = [
        Record("a", "passed_first", 1),
        Record("b", "self_healed", 2),
        Record("c", "crashed", 3),
        Record("d", "wrong", 1),
    ]
    s = summarize(rows)
    assert (s["solved"], s["crashed_at_first"], s["healed_of_crashed"]) == (2, 2, 1)
    lo, hi = wilson(2, 4)
    assert 0 < lo < 0.5 < hi < 1


class _Scripted:
    """A model that gives these replies in turn."""

    name = "scripted"

    def __init__(self, *replies: str) -> None:
        self.replies = list(replies)
        self.asked: list[str] = []

    def ask(self, messages: list[dict[str, str]]) -> tuple[str, int, int]:
        self.asked.append(messages[-1]["content"])
        return self.replies.pop(0), 10, 5


def _program(value: object) -> str:
    return f"```python\n{value!r}\n```"


@pytest.fixture
def fake_run(monkeypatch: pytest.MonkeyPatch) -> None:
    """A program is a Python literal: its value is the answer, "boom" crashes."""

    def run(_executor: object, _task: Task, code: str, _attempt: int) -> SimpleNamespace:
        value = ast.literal_eval(code)
        crashed = value == "boom"
        return SimpleNamespace(
            ok=not crashed,
            result=None if crashed else {"answer": value},
            stderr="",
            error_detail="it crashed" if crashed else None,
        )

    monkeypatch.setattr(harness, "run_program", run)


def _solve(model: _Scripted, reviews: int) -> Record:
    task = Task("q", "question", lambda c: c, lambda r: r.get("answer") == 7)
    return harness.solve(model, None, task, reviews=reviews)  # type: ignore[arg-type]


@pytest.mark.usefixtures("fake_run")
def test_without_reviews_the_first_clean_answer_counts() -> None:
    model = _Scripted(_program(3))
    record = _solve(model, 0)
    assert (record.outcome, record.attempts, record.before_review) == ("wrong", 1, "")


@pytest.mark.usefixtures("fake_run")
def test_crashes_are_repaired_within_the_budget() -> None:
    assert _solve(_Scripted(_program("boom"), _program(7)), 0).outcome == "self_healed"
    record = _solve(_Scripted(*[_program("boom")] * 3), 0)
    assert (record.outcome, record.attempts) == ("crashed", 3)


@pytest.mark.usefixtures("fake_run")
def test_a_review_can_correct_or_spoil_an_answer() -> None:
    model = _Scripted(_program(3), _program(7), "CORRECT")
    fixed = _solve(model, 2)
    assert (fixed.before_review, fixed.outcome, fixed.attempts) == ("wrong", "self_healed", 2)
    assert '{"answer": 3}' in model.asked[1]
    assert fixed.tokens_in == 30
    spoiled = _solve(_Scripted(_program(7), _program(3), "CORRECT"), 2)
    kept = _solve(_Scripted(_program(7), "CORRECT"), 2)
    assert kept.outcome == "passed_first"
    review = summarize([fixed, spoiled, kept])["review"]
    assert (review["reviewed"], review["corrected"], review["spoiled"]) == (3, 1, 1)


@pytest.mark.usefixtures("fake_run")
def test_a_review_that_only_crashes_keeps_the_earlier_answer() -> None:
    record = _solve(_Scripted(_program(7), *[_program("boom")] * 3), 2)
    assert record.outcome == "passed_first"
    assert record.result == {"answer": 7}


def test_thinking_has_no_token_limit_and_no_thinking_keeps_the_old_one() -> None:
    assert harness.ChatModel("u", "m", reasoning_effort="none")._body["max_tokens"] == 2048
    assert "max_tokens" not in harness.ChatModel("u", "m", reasoning_effort="medium")._body
