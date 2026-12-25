"""Expected answers, worked out from the CLEAN tables with the standard library
only. The reference solutions in cases.py work from the DIRTY tables with
pandas; the two must agree, which also shows every dirty table is recoverable.
"""

from __future__ import annotations

import csv
from collections import defaultdict
from collections.abc import Callable
from decimal import Decimal
from pathlib import Path

HERE = Path(__file__).resolve().parent


def _rows(dataset: str, table: str | None = None) -> list[dict[str, str]]:
    path = HERE / "clean" / dataset / f"{table or dataset}.csv"
    with path.open(newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def _mean(values: list[Decimal]) -> float:
    return float(sum(values) / len(values))


def _nums(rows: list[dict[str, str]], column: str) -> list[Decimal]:
    return [Decimal(r[column]) for r in rows if r[column] != ""]


def _best(rows: list[dict[str, str]], key: str, column: str) -> str:
    totals: dict[str, Decimal] = defaultdict(Decimal)
    for r in rows:
        if r[column] != "":
            totals[r[key]] += Decimal(r[column])
    ranked = sorted(totals.items(), key=lambda kv: -kv[1])
    assert ranked[0][1] != ranked[1][1], "a tie would make the question unfair"
    return ranked[0][0]


def _shop() -> list[dict[str, str]]:
    known = {c["customer_id"]: c for c in _rows("shop", "customers")}
    return [
        {**o, **known[o["customer"]]} for o in _rows("shop", "orders") if o["customer"] in known
    ]


GOLD: dict[str, Callable[[], object]] = {
    "clinic-pune-visits": lambda: sum(r["city"] == "Pune" for r in _rows("clinic")),
    "clinic-total-fee": lambda: float(sum(_nums(_rows("clinic"), "fee"))),
    "clinic-mean-age": lambda: _mean(_nums(_rows("clinic"), "age")),
    "clinic-march-visits": lambda: sum(r["visit_date"][5:7] == "03" for r in _rows("clinic")),
    "clinic-top-city-fee": lambda: _best(_rows("clinic"), "city", "fee"),
    "library-branches": lambda: len({r["branch"] for r in _rows("library")}),
    "library-not-returned": lambda: sum(r["returned"] == "no" for r in _rows("library")),
    "library-mean-late": lambda: _mean(_nums(_rows("library"), "days_late")),
    "library-late-science": lambda: sum(
        r["genre"] == "Science" and r["days_late"] not in ("", "0") for r in _rows("library")
    ),
    "meters-total": lambda: float(sum(_nums(_rows("meters"), "usage_kwh"))),
    "meters-north-mean": lambda: _mean(
        _nums([r for r in _rows("meters") if r["zone"] == "North"], "usage_kwh")
    ),
    "meters-faulty": lambda: sum(r["usage_kwh"] == "" for r in _rows("meters")),
    "meters-top-id": lambda: max(
        (r for r in _rows("meters") if r["usage_kwh"]), key=lambda r: Decimal(r["usage_kwh"])
    )["meter_id"],
    "payroll-bonus-total": lambda: float(sum(_nums(_rows("payroll"), "bonus"))),
    "payroll-no-bonus": lambda: sum(r["bonus"] == "" for r in _rows("payroll")),
    "payroll-eng-base": lambda: _mean(
        _nums([r for r in _rows("payroll") if r["dept"] == "Engineering"], "base_salary")
    ),
    "payroll-joined-2020": lambda: sum(r["joined"] >= "2020" for r in _rows("payroll")),
    "feedback-dm-rating": lambda: _mean(
        _nums([r for r in _rows("feedback") if r["course"] == "Data Mining"], "rating")
    ),
    "feedback-low-attendance": lambda: sum(int(r["attendance"]) < 75 for r in _rows("feedback")),
    "feedback-missing": lambda: sum(r["rating"] == "" for r in _rows("feedback")),
    "shop-gold-total": lambda: float(
        sum(_nums([r for r in _shop() if r["tier"] == "Gold"], "amount"))
    ),
    "shop-kerala-orders": lambda: sum(r["state"] == "Kerala" for r in _shop()),
    "shop-unknown-customers": lambda: len(_rows("shop", "orders")) - len(_shop()),
}
