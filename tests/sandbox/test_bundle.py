"""A multi-file bundle in the real sandbox: readable, not writable, and usable
for a join end to end."""

from __future__ import annotations

import asyncio
import io

import polars as pl
import pytest

from crucible.agent import (
    AnalysisPlan,
    DatasetView,
    EvalTrace,
    FakeModel,
    ModelRole,
    run_to_completion,
)
from crucible.execution import (
    DatasetInput,
    DockerExecutor,
    ExecutionLimits,
    ExecutionProgram,
    ExecutionRequest,
)
from tests.sandbox.conftest import requires_sandbox

pytestmark = [pytest.mark.sandbox, requires_sandbox]

ITEMS = b"item,group_ref,qty\n1,g1,5\n2,g2,7\n3,g1,11\n4,g2,13\n"


def _parquet(refs: list[str], labels: list[str]) -> DatasetInput:
    buf = io.BytesIO()
    pl.DataFrame({"ref": refs, "label": labels}).write_parquet(buf)
    return DatasetInput("groups.parquet", "application/vnd.apache.parquet", "g", buf.getvalue())


CSV = DatasetInput("items.csv", "text/csv", "i", ITEMS)

HEADER = """
import json, os
import polars as pl
d = os.environ['CRUCIBLE_DATASET_DIR']
def emit(o):
    with open(os.environ['CRUCIBLE_RESULT_PATH'], 'w') as f:
        json.dump(o, f)
a = pl.read_csv(os.path.join(d, 'items.csv'))
b = pl.read_parquet(os.path.join(d, 'groups.parquet'))
"""
JOIN = (
    HEADER
    + """
j = a.join(b, left_on='group_ref', right_on='ref')
emit({'value': j.filter(pl.col('label') == 'red')['qty'].sum(), 'joined_rows': j.height,
      'columns_used': ['qty', 'label']})
"""
)
BY_POSITION = (
    HEADER
    + """
j = pl.concat([a, b], how='horizontal')
emit({'value': j.filter(pl.col('label') == 'red')['qty'].sum(), 'columns_used': ['qty']})
"""
)


def test_all_files_are_visible_and_read_only(executor: DockerExecutor) -> None:
    source = (
        HEADER
        + """
blocked = []
for name in sorted(os.listdir(d)) + ['new.csv']:
    try:
        open(os.path.join(d, name), 'a').close()
    except OSError:
        blocked.append(name)
emit({'files': sorted(os.listdir(d)), 'blocked': blocked})
"""
    )
    result = asyncio.run(
        executor.execute(
            ExecutionRequest(
                "bundle",
                "1",
                ExecutionProgram(source),
                CSV,
                extra_files=(_parquet(["g1", "g2"], ["red", "blue"]),),
            )
        )
    )
    assert result.result == {
        "files": ["groups.parquet", "items.csv"],
        "blocked": ["groups.parquet", "items.csv", "new.csv"],
    }


def _ask(executor: DockerExecutor, source: str, groups: DatasetInput) -> EvalTrace:
    plan = AnalysisPlan.model_validate(
        {
            "operation": "sum",
            "answer_kind": "numeric_scalar",
            "target_column": "qty",
            "referenced_columns": ["qty", "label"],
        }
    )
    return asyncio.run(
        run_to_completion(
            model=FakeModel(
                scripts={
                    ModelRole.PLANNER: [plan],
                    ModelRole.CODER: [source],
                    ModelRole.REPAIR: [source] * 4,
                }
            ),
            executor=executor,
            limits=ExecutionLimits(),
            question="total qty for red",
            dataset=DatasetView("v", "k", "i", "text/csv", "items.csv", profile=[]),
            dataset_bytes=ITEMS,
            extra_files=(groups,),
        )
    )


def test_join_across_files_is_answered(executor: DockerExecutor) -> None:
    trace = _ask(executor, JOIN, _parquet(["g1", "g2"], ["red", "blue"]))
    assert trace.state.terminal_reason == "answered"
    assert trace.state.answer is not None and trace.state.answer.value == 16
    assert [c.held for c in trace.state.challenge_results] == [True, True]


def test_repeated_join_key_is_not_answered_silently(executor: DockerExecutor) -> None:
    trace = _ask(executor, JOIN, _parquet(["g1", "g1", "g2"], ["red", "red", "blue"]))
    assert trace.state.answer is None
    assert "join key" in " ".join(trace.state.verification.reasons)  # type: ignore[union-attr]


def test_pairing_rows_by_position_is_caught(executor: DockerExecutor) -> None:
    labels = ["red", "blue", "red", "blue"]
    trace = _ask(executor, BY_POSITION, _parquet(["g1", "g2", "g3", "g4"], labels))
    assert trace.state.answer is None
    assert any(not c.held for c in trace.state.challenge_results)
