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


def _loans() -> Rows:
    plans = {m["email"]: m["plan"] for m in _rows("library", "members")}
    return [{**r, "plan": plans.get(r["email"], "")} for r in _rows("library", "loans")]


GOLD: dict[str, Callable[[], object]] = {
    "weather-mean-temp": lambda: _mean(float(r["celsius"]) for r in _rows("weather")),
    "weather-above-30": lambda: sum(float(r["celsius"]) > 30 for r in _rows("weather")),
    "weather-total-rain": lambda: sum(int(r["rain_mm"]) for r in _rows("weather") if r["rain_mm"]),
    "weather-wettest": lambda: _top(
        (r["station"], int(r["rain_mm"])) for r in _rows("weather") if r["rain_mm"]
    ),
    "weather-north": lambda: sum(r["wind"] == "N" for r in _rows("weather")),
    "weather-march": lambda: sum(r["day"][5:7] == "03" for r in _rows("weather")),
    "staff-mean-pay": lambda: _mean(int(r["pay"]) for r in _rows("staff")),
    "staff-hr": lambda: sum(r["dept"] == "Human Resources" for r in _rows("staff")),
    "staff-top-dept": lambda: _top(((r["dept"], int(r["pay"])) for r in _rows("staff")), mean=True),
    "staff-left": lambda: sum(r["left"] == "1" for r in _rows("staff")),
    "staff-since-2020": lambda: sum(r["start"] >= "2020" for r in _rows("staff")),
    "staff-no-manager": lambda: sum(r["manager"] == "" for r in _rows("staff")),
    "clinic-mean-high": lambda: _mean(int(r["high"]) for r in _rows("clinic")),
    "clinic-high-bp": lambda: sum(
        int(r["high"]) >= 140 or int(r["low"]) >= 90 for r in _rows("clinic")
    ),
    "clinic-mean-height": lambda: _mean(int(r["inches"]) * 2.54 for r in _rows("clinic")),
    "clinic-smokers": lambda: sum(r["smoker"] == "1" for r in _rows("clinic")),
    "clinic-low-sugar": lambda: sum(r["sugar"] == "" for r in _rows("clinic")),
    "clinic-october": lambda: sum(r["visit"][5:7] == "10" for r in _rows("clinic")),
    "sales-total": lambda: sum(int(r["cents"]) for r in _rows("sales")) / 100,
    "sales-top-country": lambda: _top((r["country"], int(r["cents"])) for r in _rows("sales")),
    "sales-after-discount": lambda: sum(
        int(r["cents"]) * (100 - int(r["discount"])) / 10_000 for r in _rows("sales")
    ),
    "sales-may": lambda: sum(r["day"][5:7] == "05" for r in _rows("sales")),
    "library-unreturned": lambda: sum(r["days"] == "" for r in _loans()),
    "library-mean-days": lambda: _mean(int(r["days"]) for r in _loans() if r["days"]),
    "library-student-loans": lambda: sum(r["plan"] == "Student" for r in _loans()),
    "library-strangers": lambda: sum(r["plan"] == "" for r in _loans()),
    "library-poetry": lambda: sum("Poetry" in r["genres"].split("|") for r in _loans()),
}
