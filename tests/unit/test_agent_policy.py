"""The anti-fabrication guard: refuse to sum IDs, but never block real amounts."""

from __future__ import annotations

import pytest

from crucible.agent.policy import check_column_semantics
from crucible.agent.schemas import AnalysisPlan
from crucible.agent.state import ColumnView


def _check(column: str, dtype: str, *, distinct: int, rows: int) -> tuple[bool, bool]:
    plan = AnalysisPlan.model_validate(
        {"operation": "sum", "answer_kind": "numeric_scalar", "target_column": column}
    )
    profile = [ColumnView(name=column, dtype=dtype, distinct_count=distinct)]
    contradiction, uncertain, _ = check_column_semantics(plan, profile, rows)
    return contradiction, uncertain


@pytest.mark.parametrize(
    ("column", "dtype", "distinct", "rows"),
    [
        ("amount", "Float64", 1000, 1000),  # unique prices are normal
        ("units", "Int64", 3, 3),  # too few rows to infer a key
        ("units", "Int64", 15, 1000),
    ],
)
def test_real_quantities_are_not_flagged(column: str, dtype: str, distinct: int, rows: int) -> None:
    assert _check(column, dtype, distinct=distinct, rows=rows) == (False, False)


@pytest.mark.parametrize(
    ("column", "dtype", "distinct", "rows"),
    [
        ("OrderID", "Int64", 3, 3),  # the name alone is enough
        ("order_id", "Float64", 1000, 1000),
        ("serial", "Int64", 1000, 1000),  # unique integers still look like a key
    ],
)
def test_identifiers_still_go_to_review(column: str, dtype: str, distinct: int, rows: int) -> None:
    assert _check(column, dtype, distinct=distinct, rows=rows) == (False, True)
