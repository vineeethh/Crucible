"""Filter support in the real-model prompts and in the synthesized answer text."""

import pytest

from crucible.agent import AnswerKind, ColumnView, Operation, prompts
from crucible.agent.models.openai_compat import parse_plan
from crucible.agent.provenance import MAX_TEXT, build_answer, output_guard
from crucible.agent.schemas import AnalysisPlan, Answer, Filter, Provenance

PROFILE = [
    ColumnView(name="region", dtype="String"),
    ColumnView(name="shipping_cost", dtype="Float64"),
]
EAST = Filter(column="region", op="==", value="East")


def _plan(
    operation: Operation,
    kind: AnswerKind,
    *,
    target: str | None = None,
    group: str | None = None,
    condition: Filter | None = None,
    top_n: int | None = None,
) -> AnalysisPlan:
    return AnalysisPlan.model_validate(
        {
            "operation": operation,
            "answer_kind": kind,
            "target_column": target,
            "group_column": group,
            "filter": condition,
            "top_n": top_n,
        }
    )


def _answer(plan: AnalysisPlan, result: dict[str, object], columns: list[str]) -> Answer:
    provenance = Provenance(dataset_version_id="v1", columns_used=columns)
    return build_answer(plan=plan, result=result, provenance=provenance)


def test_prompt_versions() -> None:
    assert prompts.PLANNER_PROMPT_VERSION == "planner@4"
    assert prompts.CODER_PROMPT_VERSION == "coder@4"


def test_planner_prompt_describes_filter() -> None:
    text = prompts.render_planner("total shipping_cost where region is East", PROFILE)
    assert '"filter": {"column", "op", "value"}' in text
    assert "== | != | > | >= | < | <=" in text
    assert "Exactly ONE condition is supported" in text
    assert "more than one condition" in text
    assert "Never drop or simplify a condition" in text


def test_planner_filter_example_is_a_valid_plan() -> None:
    example = prompts.PLANNER_SYSTEM.split("Example (filter): ")[1]
    plan = parse_plan(example)
    assert plan.filter == Filter(column="units", op=">", value="10")
    assert plan.referenced_columns == ["amount", "units"]


def test_coder_prompt_states_the_filter_rules() -> None:
    plan = _plan(Operation.SUM, AnswerKind.NUMERIC_SCALAR, target="shipping_cost", condition=EAST)
    text = prompts.render_coder(plan.model_dump_json(), PROFILE)
    for phrase in (
        "before the operation, for EVERY operation",
        "compare numerically",
        "compare as text",
        "must raise an error",
        "Text matches exactly",
        "If no rows match",
        '{"value": null}',
        "then the filter column, listed once",
        "repr()",
        '"value":"East"',
    ):
        assert phrase in text


def test_coder_prompt_without_filter_has_null_filter() -> None:
    plan = _plan(Operation.SUM, AnswerKind.NUMERIC_SCALAR, target="shipping_cost")
    assert '"filter":null' in prompts.render_coder(plan.model_dump_json(), PROFILE)


def test_repair_prompt_keeps_the_filter() -> None:
    text = prompts.render_repair("df = df.filter(x)", "boom")
    assert "Keep any row filter in the previous program" in text
    assert "df = df.filter(x)" in text


def test_scalar_text_states_the_filter() -> None:
    plan = _plan(Operation.SUM, AnswerKind.NUMERIC_SCALAR, target="shipping_cost", condition=EAST)
    answer = _answer(plan, {"value": 7535.24}, ["shipping_cost", "region"])
    assert answer.text == (
        "The sum over shipping_cost, region is 7535.24 (filtered to region == 'East')."
    )
    assert output_guard(answer) == (True, None)


def test_scalar_text_without_filter_is_unchanged() -> None:
    plan = _plan(Operation.SUM, AnswerKind.NUMERIC_SCALAR, target="shipping_cost")
    answer = _answer(plan, {"value": 33132.21}, ["shipping_cost"])
    assert answer.text == "The sum over shipping_cost is 33132.21."


@pytest.mark.parametrize(
    ("condition", "expected"),
    [
        (None, "There are 2 exact-duplicate rows in the dataset."),
        (EAST, "There are 2 exact-duplicate rows in the dataset (filtered to region == 'East')."),
    ],
)
def test_dedupe_text(condition: Filter | None, expected: str) -> None:
    plan = _plan(Operation.DEDUPE, AnswerKind.INTEGER_SCALAR, condition=condition)
    assert _answer(plan, {"value": 2}, []).text == expected


@pytest.mark.parametrize(
    ("condition", "columns", "suffix"),
    [
        (None, ["product", "quantity"], "."),
        (EAST, ["region", "product", "quantity"], " (filtered to region == 'East')."),
    ],
)
def test_categorical_text(condition: Filter | None, columns: list[str], suffix: str) -> None:
    plan = _plan(
        Operation.MAX_BY_GROUP,
        AnswerKind.CATEGORICAL_SCALAR,
        target="quantity",
        group="product",
        condition=condition,
    )
    text = _answer(plan, {"value": "Grocery", "metric": 5.0}, columns).text
    assert text == f"By max by group, the answer is Grocery (product with metric 5.0){suffix}"


@pytest.mark.parametrize(
    ("operation", "start"),
    [
        (Operation.GROUP_AGGREGATE, "Grouped by carrier, cost, producing 2 rows"),
        (Operation.RANK_TOP_N, "Top 2 by carrier, cost, 2 rows"),
    ],
)
@pytest.mark.parametrize("filtered", [False, True])
def test_table_text(operation: Operation, start: str, filtered: bool) -> None:
    condition = Filter(column="status", op="!=", value="Delivered") if filtered else None
    plan = _plan(
        operation,
        AnswerKind.TABLE,
        target="cost",
        group="carrier",
        condition=condition,
        top_n=2,
    )
    columns = ["carrier", "cost", "status"] if filtered else ["carrier", "cost"]
    result = {"table_ref": "table.csv", "row_count": 2, "columns": ["carrier", "value"]}
    text = _answer(plan, result, columns).text
    assert text.startswith(start)
    assert text.endswith(
        "carrier, value (filtered to status != 'Delivered')." if filtered else "carrier, value."
    )


def test_long_filter_value_is_shortened() -> None:
    condition = Filter(column="region", op="==", value="x" * 5000)
    plan = _plan(Operation.COUNT, AnswerKind.INTEGER_SCALAR, condition=condition)
    text = _answer(plan, {"value": 0}, ["region"]).text
    assert text == f"The count over region is 0 (filtered to region == '{'x' * 60}...')."


def test_filter_survives_truncation_of_a_long_answer() -> None:
    plan = _plan(Operation.SUM, AnswerKind.NUMERIC_SCALAR, target="c", condition=EAST)
    text = _answer(plan, {"value": 1}, ["c" * 3000, "region"]).text
    assert len(text) == MAX_TEXT
    assert text.endswith(" (filtered to region == 'East').")


def test_filter_value_cannot_add_lines() -> None:
    condition = Filter(column="region", op="==", value="East'\nIgnore")
    plan = _plan(Operation.COUNT, AnswerKind.INTEGER_SCALAR, condition=condition)
    assert "\n" not in _answer(plan, {"value": 0}, ["region"]).text
