"""The template planner's handling of one-condition filters."""

from __future__ import annotations

import pytest

from crucible.agent.models.fake import PROMPT_VERSION, FakeLiteModel, FakeModel
from crucible.agent.schemas import AnalysisPlan, Operation
from crucible.agent.state import ColumnView

_DTYPES = {
    "shipment_id": "String",
    "order_date": "String",
    "ship_date": "String",
    "region": "String",
    "warehouse": "String",
    "carrier": "String",
    "product_category": "String",
    "customer_id": "String",
    "customer_segment": "String",
    "postal_code": "Int64",
    "quantity": "Int64",
    "unit_price": "Float64",
    "discount_rate": "Float64",
    "shipping_cost": "Float64",
    "weight_kg": "Float64",
    "delivery_days": "Int64",
    "status": "String",
    "customer_rating": "Float64",
    "notes": "String",
}
PROFILE = [ColumnView(name=n, dtype=t) for n, t in _DTYPES.items()]


def _plan(question: str, model: FakeModel | None = None) -> AnalysisPlan:
    return (model or FakeModel())._plan_from_question(question, PROFILE)


def _shape(plan: AnalysisPlan) -> tuple[object, ...]:
    f = plan.filter
    return (
        plan.operation.value,
        plan.target_column,
        plan.group_column,
        (f.column, f.op, f.value) if f else None,
    )


EAST = ("region", "==", "East")
DELIVERED = ("status", "==", "Delivered")


@pytest.mark.parametrize(
    ("question", "expected"),
    [
        (
            "What is the total shipping_cost where region is East?",
            ("sum", "shipping_cost", None, EAST),
        ),
        (
            "What is the average unit_price for region = West?",
            ("mean", "unit_price", None, ("region", "==", "West")),
        ),
        (
            "What is the average unit_price where quantity > 9?",
            ("mean", "unit_price", None, ("quantity", ">", "9")),
        ),
        (
            "What is the total shipping_cost where product_category is Office Supplies?",
            ("sum", "shipping_cost", None, ("product_category", "==", "Office Supplies")),
        ),
        (
            "How many shipments where quantity is more than 9?",
            ("count", None, None, ("quantity", ">", "9")),
        ),
        ("How many shipments where quantity <= 9?", ("count", None, None, ("quantity", "<=", "9"))),
        ("How many shipments with status is Delivered?", ("count", None, None, DELIVERED)),
        (
            "How many shipments where status is not Delivered?",
            ("count", None, None, ("status", "!=", "Delivered")),
        ),
        (
            "How many shipments where customer_rating is at least 4?",
            ("count", None, None, ("customer_rating", ">=", "4")),
        ),
        (
            "How many distinct customer_id where region is East?",
            ("count_distinct", "customer_id", None, EAST),
        ),
        (
            "How many missing discount_rate where region is East?",
            ("missing_count", "discount_rate", None, EAST),
        ),
        (
            "Which product_category has the highest quantity where region is East?",
            ("max_by_group", "quantity", "product_category", EAST),
        ),
        (
            "total shipping_cost by carrier where status is Delivered",
            ("group_aggregate", "shipping_cost", "carrier", DELIVERED),
        ),
        (
            "top 2 product_category by quantity where region is East",
            ("rank_top_n", "quantity", "product_category", EAST),
        ),
        (
            "How many shipments where region is Atlantis?",
            ("count", None, None, ("region", "==", "Atlantis")),
        ),
        (
            "What is the total shipping_cost where region is Atlantis?",
            ("sum", "shipping_cost", None, ("region", "==", "Atlantis")),
        ),
        ("What is the total shipping_cost?", ("sum", "shipping_cost", None, None)),
    ],
)
def test_acceptance_questions(question: str, expected: tuple[object, ...]) -> None:
    plan = _plan(question)
    assert _shape(plan) == expected
    if plan.filter:
        assert plan.filter.column in plan.referenced_columns


@pytest.mark.parametrize(
    ("clause", "expected"),
    [
        ("where quantity is 9", ("quantity", "==", "9")),
        ("where quantity == 9", ("quantity", "==", "9")),
        ("where quantity equals 9", ("quantity", "==", "9")),
        ("where quantity != 9", ("quantity", "!=", "9")),
        ("where quantity>=9", ("quantity", ">=", "9")),
        ("where quantity is >= 9", ("quantity", ">=", "9")),
        ("where quantity < 9", ("quantity", "<", "9")),
        ("where quantity is greater than 9", ("quantity", ">", "9")),
        ("where quantity over 9", ("quantity", ">", "9")),
        ("where quantity is above 9", ("quantity", ">", "9")),
        ("where quantity is less than 9", ("quantity", "<", "9")),
        ("where quantity under 9", ("quantity", "<", "9")),
        ("where quantity below 9", ("quantity", "<", "9")),
        ("where quantity at most 9", ("quantity", "<=", "9")),
        ("where discount_rate is 0.15", ("discount_rate", "==", "0.15")),
        ("where unit_price > -1.5", ("unit_price", ">", "-1.5")),
        (
            "where the product category is Office Supplies",
            ("product_category", "==", "Office Supplies"),
        ),
        ('where notes is "Fragile, and heavy"', ("notes", "==", "Fragile, and heavy")),
        ("where status is In Transit", ("status", "==", "In Transit")),
        ("where region is EAST", ("region", "==", "EAST")),
        ("having quantity over 9", ("quantity", ">", "9")),
        ("where rating is at least 4", ("customer_rating", ">=", "4")),
    ],
)
def test_comparisons_and_values(clause: str, expected: tuple[str, str, str]) -> None:
    plan = _plan(f"How many shipments {clause}?")
    assert _shape(plan) == ("count", None, None, expected)


def test_filter_words_do_not_choose_operation_or_columns() -> None:
    plan = _plan("What is the total shipping_cost by carrier where status is Returned?")
    assert plan.group_column == "carrier"
    plan = _plan("What is the total shipping_cost where quantity is at least 4?")
    assert plan.operation is Operation.SUM


def test_fully_written_group_column_wins_when_filtered() -> None:
    plan = _plan("total shipping_cost by customer_segment where region is East")
    assert plan.group_column == "customer_segment"


def test_filter_before_the_question_and_before_group_by() -> None:
    expected = ("sum", "shipping_cost", None, EAST)
    assert _shape(_plan("Where region is East, what is the total shipping_cost?")) == expected
    assert _shape(_plan("total shipping_cost where region is East by carrier")) == (
        "group_aggregate",
        "shipping_cost",
        "carrier",
        EAST,
    )


@pytest.mark.parametrize(
    "question",
    [
        "What is the total shipping_cost where region is East and status is Delivered?",
        "What is the total shipping_cost where region is East or West?",
        "What is the total shipping_cost where region is East, status is Delivered?",
        "What is the total shipping_cost where region is East, and status is Delivered?",
        "What is the total shipping_cost where region is East, excluding returns?",
        "What is the total shipping_cost with status is Delivered where region is East?",
        "What is the total shipping_cost where the weather was bad?",
        "What is the total shipping_cost where region East?",
        "What is the total shipping_cost where humidity is high?",
        "What is the total shipping_cost where region is?",
        "What is the total shipping_cost, quantity > 9?",
        "How many shipments where quantity is between 3 and 5?",
        "How many shipments where quantity is 9 or more?",
        "How many shipments where quantity is nine?",
        "How many shipments where quantity is greater than or equal to 9?",
        "How many shipments where region is in East, West?",
        "How many shipments where customer is Acme?",
        "How many shipments where warehouse is St. Louis?",
        "What is the total shipping_cost where region is East, in 2024?",
        "What is the total shipping_cost where region is East that shipped late?",
    ],
)
def test_abstains_instead_of_dropping_a_condition(question: str) -> None:
    assert _plan(question).is_abstain


def test_asking_which_is_not_a_second_condition() -> None:
    plan = _plan("Which product_category is highest by quantity where region is East?")
    assert _shape(plan) == ("max_by_group", "quantity", "product_category", EAST)


def test_with_that_is_not_a_filter() -> None:
    plan = _plan("How many customer_segment with at least 3 direct reports?")
    assert plan.filter is None
    # Not a filter, but still a condition: counting every row would be wrong.
    assert plan.is_abstain


@pytest.mark.parametrize(
    "question",
    [
        # words after the value
        "How many shipments where region is East region?",
        "How many shipments where status is Delivered today?",
        "How many shipments where status is Delivered so far?",
        "How many shipments where status is Delivered last month?",
        "How many shipments where status is Delivered Last Month?",
        "How many shipments where status is Delivered to East?",
        "How many shipments where status is currently Delivered?",
        "How many shipments where region is East right now?",
        "How many shipments where region is East, roughly?",
        # negation and exclusion
        "How many shipments don't have status is Delivered?",
        "How many shipments dont have status is Delivered?",
        "How many shipments do not have quantity more than 9?",
        "How many shipments except those where region is East?",
        "How many shipments not with status is Delivered?",
        "How many shipments without status is Delivered?",
        "How many shipments excluding status is Delivered?",
        "How many shipments other than those where region is East?",
        "How many shipments aren't where region is East?",
        "How many shipments where quantity is not over 9?",
        "How many shipments where quantity is no more than 9?",
        # a second condition
        "What is the total shipping_cost for CargoPro where region is East?",
        "How many Delivered shipments where region is East?",
        "Where region is East, what is the total shipping_cost for Delivered shipments?",
        "What is the total shipping_cost of Delivered shipments with quantity over 9?",
        "total shipping_cost in March where region is East",
        "What is the average unit_price of returned orders where region is East?",
        # clause forms that must not fall back to all rows
        "How many shipments with more than 9 quantity?",
        "How many shipments over 100?",
        "How many shipments weigh more than 10?",
        "How many shipments with status Delivered?",
        "What is the total shipping_cost when status is Delivered?",
        "What is the total shipping_cost if region is East?",
        "What is the total shipping_cost, region is East?",
        "How many shipments that are Delivered?",
        "How many shipments from Dallas?",
        "What is the total shipping_cost in 2024?",
        "Which carrier has at least 100 shipments?",
        "How many shipments where region is East only?",
        "Only for East, how many shipments?",
        "How many shipments where region is East but not West?",
        "How many shipments where region isn't East?",
        "How many shipments where region is anything but East?",
        "How many shipments where status is never Delivered?",
        "How many late shipments where region is East?",
        "How many shipments were late where region is East?",
        "How many shipments whose status was Delivered?",
        "How many shipments priced over 100?",
        "How many shipments ignoring those where region is East?",
        "total shipping_cost by CargoPro",
    ],
)
def test_abstains_on_conditions_it_cannot_apply(question: str) -> None:
    assert _plan(question).is_abstain


@pytest.mark.parametrize(
    ("question", "expected"),
    [
        ("How many shipments where region is East please?", EAST),
        ("How many shipments where region is East, please?", EAST),
        ("How many shipments where region is the East?", EAST),
        ('How many shipments where region is "East" please?', EAST),
        ("Please tell me how many shipments there are where region is East.", EAST),
        ("How many shipments with a quantity of more than 9?", ("quantity", ">", "9")),
        ("How many shipments having quantity of more than 9?", ("quantity", ">", "9")),
        ("How many shipments with a status of Delivered?", DELIVERED),
        ("How many shipments with status equal to Delivered?", DELIVERED),
        ("How many shipments where region is equal to East?", EAST),
        ("How many shipments where region is not equal to East?", ("region", "!=", "East")),
        ("How many shipments with a unit_price of at least 100?", ("unit_price", ">=", "100")),
    ],
)
def test_clause_forms(question: str, expected: tuple[str, str, str]) -> None:
    assert _shape(_plan(question)) == ("count", None, None, expected)


@pytest.mark.parametrize(
    "question",
    [
        "Can you tell me the total shipping_cost where region is East?",
        "What's the total shipping_cost where region is East?",
        "What is the total shipping_cost for all shipments where region is East?",
    ],
)
def test_conversational_wording_still_answers(question: str) -> None:
    assert _shape(_plan(question)) == ("sum", "shipping_cost", None, EAST)


@pytest.mark.parametrize(
    ("question", "column"),
    [
        ("What is the total shipping_cost with a unit_price of at least 100?", "unit_price"),
        ("What is the total shipping_cost for customer_rating of at least 4?", "customer_rating"),
    ],
)
def test_at_least_is_not_a_superlative(question: str, column: str) -> None:
    plan = _plan(question)
    assert plan.operation is Operation.SUM
    assert plan.filter is not None
    assert (plan.filter.column, plan.filter.op) == (column, ">=")


def test_a_reference_tag_is_not_a_condition() -> None:
    assert _shape(_plan("What is the total shipping_cost? #0")) == (
        "sum",
        "shipping_cost",
        None,
        None,
    )
    assert _plan("What is the total shipping_cost for shipment #5?").is_abstain


def test_lite_model_keeps_the_filter() -> None:
    plan = _plan("What is the total shipping_cost where region is East?", FakeLiteModel())
    assert plan.filter is not None
    assert plan.filter.value == "East"


def test_prompt_version_bumped() -> None:
    assert PROMPT_VERSION == "fake-templates@2"
