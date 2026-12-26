"""Expected answers from the clean tables, standard library only."""

from __future__ import annotations

import csv
from collections import defaultdict
from collections.abc import Callable, Iterable
from pathlib import Path

HERE = Path(__file__).resolve().parent
Rows = list[dict[str, str]]


def _rows(dataset: str, table: str | None = None) -> Rows:
    path = HERE / "clean" / dataset / f"{table or dataset}.csv"
    with path.open(newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def _mean(values: Iterable[float]) -> float:
    v = list(values)
    return sum(v) / len(v)


def _top(pairs: Iterable[tuple[str, float]], *, mean: bool = False) -> str:
    groups: dict[str, list[float]] = defaultdict(list)
    for k, v in pairs:
        groups[k].append(v)
    ranked = sorted(((_mean(v) if mean else sum(v), k) for k, v in groups.items()), reverse=True)
    assert ranked[0][0] != ranked[1][0], "a tie would make the question unfair"
    return ranked[0][1]


def _marks() -> Rows:
    pupils = {p["pupil"]: p for p in _rows("school", "pupils")}
    subjects = {s["code"]: s for s in _rows("school", "subjects")}
    return [{**m, **pupils[m["pupil"]], **subjects[m["code"]]} for m in _rows("school", "marks")]


GOLD: dict[str, Callable[[], object]] = {
    "ledger-net": lambda: sum(int(r["amount"]) for r in _rows("ledger")),
    "ledger-refunds": lambda: sum(int(r["amount"]) < 0 for r in _rows("ledger")),
    "ledger-june": lambda: sum(r["posted"][5:7] == "06" for r in _rows("ledger")),
    "ledger-top-account": lambda: _top((r["account"], int(r["amount"])) for r in _rows("ledger")),
    "ledger-count": lambda: len(_rows("ledger")),
    "trips-total-km": lambda: sum(int(r["metres"]) for r in _rows("trips")) / 1000,
    "trips-mean-minutes": lambda: _mean(int(r["minutes"]) for r in _rows("trips")),
    "trips-over-hour": lambda: sum(int(r["minutes"]) > 60 for r in _rows("trips")),
    "trips-best-driver": lambda: _top(
        ((r["driver"], float(r["rating"])) for r in _rows("trips") if r["rating"]), mean=True
    ),
    "survey-email": lambda: sum("Email" in r["apps"].split("|") for r in _rows("survey")),
    "survey-mean-age": lambda: _mean(int(r["age"]) for r in _rows("survey")),
    "survey-three-apps": lambda: sum(len(r["apps"].split("|")) == 3 for r in _rows("survey")),
    "survey-low-band": lambda: sum(r["band_low"] == "0" for r in _rows("survey")),
    "stock-total": lambda: sum(int(r["qty"]) for r in _rows("stock")),
    "stock-empty-shelf": lambda: sum(int(r["qty"]) for r in _rows("stock") if r["shelf"] == "B2"),
    "stock-largest": lambda: max(_rows("stock"), key=lambda r: int(r["qty"]))["sku"],
    "school-physics-mean": lambda: _mean(
        int(m["mark"]) for m in _marks() if m["subject"] == "Physics" and m["mark"]
    ),
    "school-top-house": lambda: _top(
        ((m["house"], int(m["mark"])) for m in _marks() if m["mark"]), mean=True
    ),
    "school-absent": lambda: sum(m["mark"] == "" for m in _marks()),
    "school-year10-history": lambda: sum(
        m["year"] == "10" and m["subject"] == "History" and m["mark"] != "" and int(m["mark"]) >= 60
        for m in _marks()
    ),
}
