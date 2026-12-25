"""One-condition questions (task A1) against the REAL sandbox.

Every question in the acceptance table of docs/tasks/a1-filters-agents.md runs
end to end over datasets/shipments_2024_v1.csv. The expected values were
calculated separately with Python's `csv` module, not by the agent.
"""

from __future__ import annotations

import asyncio
import csv
import io
from pathlib import Path
from typing import Any

import polars as pl
import pytest

from crucible.agent import ColumnView, FakeModel, run_agent
from crucible.execution import DockerExecutor, ExecutionLimits, docker_runner
from tests.sandbox.conftest import requires_sandbox
from tests.support.agent_fakes import InMemoryPersistence

pytestmark = [pytest.mark.sandbox, requires_sandbox]

DATASET = Path(__file__).resolve().parents[2] / "datasets" / "shipments_2024_v1.csv"
CSV = DATASET.read_bytes()
FRAME = pl.read_csv(DATASET)
PROFILE = [
    ColumnView(
        name=series.name,
        dtype=str(series.dtype),
        distinct_count=series.drop_nulls().n_unique(),
        null_count=series.null_count(),
    )
    for series in FRAME.get_columns()
]


def _ask(executor: DockerExecutor, question: str) -> tuple[str, InMemoryPersistence]:
    p = InMemoryPersistence()
    p.add_run("r1", question=question, profile=PROFILE, content=CSV, row_count=FRAME.height)
    outcome = asyncio.run(
        run_agent(
            p,
            model=FakeModel(),
            executor=executor,
            limits=ExecutionLimits(wall_seconds=25),
            run_id="r1",
        )
    )
    return outcome, p


def _answer(executor: DockerExecutor, question: str) -> dict[str, Any]:
    outcome, p = _ask(executor, question)
    assert outcome == "answered"
    answer, _ = p.results["r1"]
    assert answer is not None
    return answer


def _assert_filter_column(answer: dict[str, Any], filter_column: str | None) -> None:
    """Contract rule 5: the filter column appears once, after the others."""
    if filter_column is None:
        return
    columns = answer["provenance"]["columns_used"]
    assert columns.count(filter_column) == 1
    assert columns[-1] == filter_column


@pytest.fixture
def tables(monkeypatch: pytest.MonkeyPatch) -> list[list[list[str]]]:
    """Data rows of every CSV table the sandbox produces. The executor deletes
    its work directory after each run, so the rows are read during collection."""
    captured: list[list[list[str]]] = []
    original = docker_runner.collect_results

    def _capture(results_dir: Path, limits: ExecutionLimits) -> Any:
        parsed = original(results_dir, limits)
        for artifact in parsed.artifacts:
            if artifact.name.endswith(".csv"):
                text = (results_dir / artifact.name).read_text(encoding="utf-8")
                captured.append(list(csv.reader(io.StringIO(text)))[1:])
        return parsed

    monkeypatch.setattr(docker_runner, "collect_results", _capture)
    return captured


@pytest.mark.parametrize(
    ("question", "expected", "filter_column"),
    [
        ("What is the total shipping_cost where region is East?", 7535.24, "region"),
        ("What is the average unit_price for region = West?", 456.9400308641975, "region"),
        ("What is the average unit_price where quantity > 9?", 486.3597321428571, "quantity"),
        (
            "What is the total shipping_cost where product_category is Office Supplies?",
            4082.75,
            "product_category",
        ),
        ("What is the total shipping_cost?", 33132.21, None),
    ],
)
def test_decimal_answers(
    executor: DockerExecutor, question: str, expected: float, filter_column: str | None
) -> None:
    answer = _answer(executor, question)

    assert answer["value"] == pytest.approx(expected)
    _assert_filter_column(answer, filter_column)


@pytest.mark.parametrize(
    ("question", "expected", "filter_column"),
    [
        ("How many shipments where quantity is more than 9?", 112, "quantity"),
        ("How many shipments where quantity <= 9?", 1100, "quantity"),
        ("How many shipments with status is Delivered?", 1039, "status"),
        ("How many shipments where status is not Delivered?", 173, "status"),
        ("How many shipments where customer_rating is at least 4?", 778, "customer_rating"),
        ("How many distinct customer_id where region is East?", 80, "region"),
        ("How many missing discount_rate where region is East?", 6, "region"),
        ("How many shipments where region is Atlantis?", 0, "region"),
    ],
)
def test_count_answers(
    executor: DockerExecutor, question: str, expected: int, filter_column: str
) -> None:
    answer = _answer(executor, question)

    assert answer["value"] == expected
    _assert_filter_column(answer, filter_column)


def test_group_max_is_filtered(executor: DockerExecutor) -> None:
    answer = _answer(
        executor, "Which product_category has the highest quantity where region is East?"
    )

    assert answer["value"] == "Grocery"
    _assert_filter_column(answer, "region")


def test_group_aggregate_is_filtered(
    executor: DockerExecutor, tables: list[list[list[str]]]
) -> None:
    answer = _answer(executor, "total shipping_cost by carrier where status is Delivered")

    totals = {row[0]: float(row[-1]) for row in tables[0]}
    assert totals == pytest.approx(
        {
            "BlueLine": 4902.40,
            "CargoPro": 4477.22,
            "FastFreight": 6457.43,
            "ParcelOne": 3960.47,
            "SwiftShip": 7357.07,
        }
    )
    assert answer["row_count"] == 5
    _assert_filter_column(answer, "status")


def test_top_n_is_filtered(executor: DockerExecutor, tables: list[list[list[str]]]) -> None:
    answer = _answer(executor, "top 2 product_category by quantity where region is East")

    ranked = [(row[0], float(row[-1])) for row in tables[0]]
    assert ranked == [("Grocery", 1133.0), ("Apparel", 958.0)]
    assert answer["row_count"] == 2
    _assert_filter_column(answer, "region")


def test_sum_over_no_rows_goes_to_review(executor: DockerExecutor) -> None:
    outcome, p = _ask(executor, "What is the total shipping_cost where region is Atlantis?")

    assert outcome == "interrupted"
    assert p.status_of("r1") == "waiting_review"


@pytest.mark.parametrize(
    "question",
    [
        "What is the total shipping_cost where region is East and status is Delivered?",
        "What is the total shipping_cost where the weather was bad?",
    ],
)
def test_unsupported_condition_abstains(executor: DockerExecutor, question: str) -> None:
    outcome, p = _ask(executor, question)

    assert outcome == "abstained"
    assert p.results["r1"][0] is None
