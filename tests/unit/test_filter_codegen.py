"""Generated programs must filter rows before every operation."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from crucible.agent.models.codegen import generate_source
from crucible.agent.schemas import AnalysisPlan, AnswerKind, Filter, Operation

CSV = """region,product,qty,price,note
East,Apple,2,10.0,a
East,Apple,2,10.0,a
East,Pear,9,30.0,
East,Pear,10,,b
West,Plum,11,100.0,
West,Apple,100,200.0,c
EAST,Fig,1,1000.0,d
 East,Fig,1,1000.0,e
"""

EAST = Filter(column="region", value="East")
NOWHERE = Filter(column="region", value="Atlantis")


def _plan(operation: Operation, **fields: Any) -> AnalysisPlan:
    kind = (
        AnswerKind.TABLE
        if operation in (Operation.GROUP_AGGREGATE, Operation.RANK_TOP_N)
        else AnswerKind.NUMERIC_SCALAR
    )
    return AnalysisPlan.model_validate({"operation": operation, "answer_kind": kind, **fields})


def _execute(
    source: str, tmp_path: Path, csv: str = CSV
) -> tuple[subprocess.CompletedProcess[str], dict[str, Any] | None]:
    data = tmp_path / "data.csv"
    out = tmp_path / "result.json"
    data.write_text(csv, encoding="utf-8")
    out.unlink(missing_ok=True)
    proc = subprocess.run(
        [sys.executable, "-c", source],
        env={**os.environ, "CRUCIBLE_DATASET_PATH": str(data), "CRUCIBLE_RESULT_PATH": str(out)},
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    return proc, json.loads(out.read_text()) if out.exists() else None


def _result(plan: AnalysisPlan, tmp_path: Path, csv: str = CSV) -> dict[str, Any]:
    proc, result = _execute(generate_source(plan), tmp_path, csv)
    assert proc.returncode == 0, proc.stderr
    assert result is not None
    return result


@pytest.mark.parametrize(
    ("operation", "fields", "value", "used"),
    [
        (Operation.SUM, {"target_column": "price"}, 50.0, ["price", "region"]),
        (Operation.MEAN, {"target_column": "price"}, 50.0 / 3, ["price", "region"]),
        (Operation.COUNT, {}, 4, ["region"]),
        (Operation.COUNT_DISTINCT, {"target_column": "product"}, 2, ["product", "region"]),
        (Operation.MISSING_COUNT, {"target_column": "note"}, 1, ["note", "region"]),
    ],
)
def test_scalar_operations_are_filtered(
    operation: Operation,
    fields: dict[str, Any],
    value: float,
    used: list[str],
    tmp_path: Path,
) -> None:
    result = _result(_plan(operation, filter=EAST, **fields), tmp_path)
    assert result["value"] == pytest.approx(value)
    assert result["columns_used"] == used


def test_dedupe_is_filtered(tmp_path: Path) -> None:
    # One duplicate pair among the East rows and another among the West rows.
    result = _result(_plan(Operation.DEDUPE, filter=EAST), tmp_path, CSV + "West,Plum,11,100.0,\n")
    assert result["value"] == 1
    assert result["columns_used"] == ["region"]


@pytest.mark.parametrize(
    ("operation", "value", "metric"),
    [(Operation.MAX_BY_GROUP, "Pear", 19.0), (Operation.MIN_BY_GROUP, "Apple", 4.0)],
)
def test_extreme_by_group_is_filtered(
    operation: Operation, value: str, metric: float, tmp_path: Path
) -> None:
    plan = _plan(operation, target_column="qty", group_column="product", filter=EAST)
    result = _result(plan, tmp_path)
    assert (result["value"], result["metric"]) == (value, metric)
    assert result["columns_used"] == ["product", "qty", "region"]


def test_group_aggregate_is_filtered(tmp_path: Path) -> None:
    plan = _plan(
        Operation.GROUP_AGGREGATE, target_column="qty", group_column="product", filter=EAST
    )
    result = _result(plan, tmp_path)
    assert result["value"] == [{"product": "Apple", "value": 4}, {"product": "Pear", "value": 19}]
    assert result["columns_used"] == ["product", "qty", "region"]
    assert (tmp_path / "table.csv").exists()


def test_rank_top_n_is_filtered(tmp_path: Path) -> None:
    plan = _plan(
        Operation.RANK_TOP_N, target_column="qty", group_column="product", top_n=1, filter=EAST
    )
    result = _result(plan, tmp_path)
    assert result["value"] == [{"product": "Pear", "value": 19}]
    assert result["columns_used"] == ["product", "qty", "region"]


def test_filter_column_is_listed_once(tmp_path: Path) -> None:
    plan = _plan(Operation.SUM, target_column="qty", filter=Filter(column="qty", op=">", value="9"))
    result = _result(plan, tmp_path)
    assert result["value"] == 121.0
    assert result["columns_used"] == ["qty"]


# qty holds 2, 2, 9, 10, 11, 100, 1, 1. Compared as text, "> 9" would match nothing.
@pytest.mark.parametrize(
    ("op", "count"), [("==", 1), ("!=", 7), (">", 3), (">=", 4), ("<", 4), ("<=", 5)]
)
def test_numeric_comparisons_are_not_textual(op: str, count: int, tmp_path: Path) -> None:
    plan = _plan(Operation.COUNT, filter=Filter(column="qty", op=op, value="9"))
    assert _result(plan, tmp_path)["value"] == count


@pytest.mark.parametrize("value", ["10", "10.0", " 10 "])
def test_numeric_value_is_converted(value: str, tmp_path: Path) -> None:
    plan = _plan(Operation.COUNT, filter=Filter(column="qty", value=value))
    assert _result(plan, tmp_path)["value"] == 1


@pytest.mark.parametrize(("value", "count"), [("East", 4), ("EAST", 1), (" East", 1), ("east", 0)])
def test_text_matches_exactly(value: str, count: int, tmp_path: Path) -> None:
    plan = _plan(Operation.COUNT, filter=Filter(column="region", value=value))
    assert _result(plan, tmp_path)["value"] == count


@pytest.mark.parametrize(
    "operation",
    [Operation.COUNT, Operation.COUNT_DISTINCT, Operation.MISSING_COUNT, Operation.DEDUPE],
)
def test_no_matching_rows_counts_zero(operation: Operation, tmp_path: Path) -> None:
    # Unfiltered, every one of these is above zero on this data.
    plan = _plan(operation, target_column="note", filter=NOWHERE)
    assert _result(plan, tmp_path)["value"] == 0


@pytest.mark.parametrize(
    "operation",
    [
        Operation.SUM,
        Operation.MEAN,
        Operation.MAX_BY_GROUP,
        Operation.MIN_BY_GROUP,
        Operation.GROUP_AGGREGATE,
        Operation.RANK_TOP_N,
    ],
)
def test_no_matching_rows_has_no_value(operation: Operation, tmp_path: Path) -> None:
    plan = _plan(operation, target_column="qty", group_column="product", top_n=2, filter=NOWHERE)
    result = _result(plan, tmp_path)
    assert result["value"] is None
    assert result["operation"] == operation.value
    assert result["columns_used"][-1] == "region"
    assert "table_ref" not in result


def test_mean_of_only_missing_values_has_no_value(tmp_path: Path) -> None:
    plan = _plan(
        Operation.MEAN, target_column="price", filter=Filter(column="qty", op="==", value="10")
    )
    assert _result(plan, tmp_path)["value"] is None


@pytest.mark.parametrize("value", ["many", "", "nan", "inf"])
def test_non_numeric_value_on_numeric_column_fails(value: str, tmp_path: Path) -> None:
    plan = _plan(Operation.COUNT, filter=Filter(column="qty", value=value))
    proc, result = _execute(generate_source(plan), tmp_path)
    assert proc.returncode != 0
    assert "ValueError" in proc.stderr
    assert result is None


def test_quotes_in_column_names_and_values(tmp_path: Path) -> None:
    column = """it's a "col\""""
    value = """O'Brien "Bo\" \\ {x}"""
    # Polars keeps a header's quotes as written, so only the value is CSV-escaped.
    quoted = '"' + value.replace('"', '""') + '"'
    csv = f"{column},n\n{quoted},3\nother,4\n"
    plan = _plan(Operation.SUM, target_column="n", filter=Filter(column=column, value=value))
    result = _result(plan, tmp_path, csv)
    assert result["value"] == 3.0
    assert result["columns_used"] == ["n", column]


@pytest.mark.parametrize(
    "hostile", ["'); raise SystemExit(7) #", '"""\nraise SystemExit(7)\n', "a\u2028b\\"]
)
def test_hostile_filter_text_stays_a_literal(hostile: str, tmp_path: Path) -> None:
    by_value = _plan(
        Operation.SUM, target_column="qty", filter=Filter(column="region", value=hostile)
    )
    assert _result(by_value, tmp_path)["value"] is None
    by_column = _plan(Operation.SUM, target_column="qty", filter=Filter(column=hostile, value="x"))
    proc, _ = _execute(generate_source(by_column), tmp_path)
    assert proc.returncode == 1
    assert "ColumnNotFoundError" in proc.stderr or "KeyError" in proc.stderr


def test_unfiltered_plan_reads_every_row(tmp_path: Path) -> None:
    plan = _plan(Operation.SUM, target_column="qty")
    assert "filter" not in generate_source(plan)
    result = _result(plan, tmp_path)
    assert result["value"] == 136.0
    assert result["columns_used"] == ["qty"]
