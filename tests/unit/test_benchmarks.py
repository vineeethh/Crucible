"""The benchmark harness and the committed messy dataset. No Docker, no model."""

from __future__ import annotations

from pathlib import Path

import pytest
from evals.benchmarks import dabench, messy
from evals.benchmarks.harness import ABSTAIN, Record, extract_code, summarize, wilson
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
