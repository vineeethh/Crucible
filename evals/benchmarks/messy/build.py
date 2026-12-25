"""Generate the messy benchmark: every table twice, clean and dirty.

    uv run python -m evals.benchmarks.messy.build

The clean tables are the truth. The dirty ones are the same rows with faults
that turn up in real exports. Every fault can be undone from the file itself and
what the question says, so a careful analyst reaches the clean answer.
Synthetic data, fixed seed.
"""

from __future__ import annotations

import csv
import random
from collections.abc import Callable
from datetime import date, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
Row = dict[str, object]


def _case(rng: random.Random, text: str) -> str:
    """The same label typed by different people."""
    return rng.choice([text, text, text.upper(), text.lower(), f" {text}", f"{text} "])


def _blank(rng: random.Random) -> str:
    return rng.choice(["", "", "N/A", "-", "n/a"])


def _repeat_rows(rng: random.Random, rows: list[Row], count: int) -> list[Row]:
    """The same export pasted twice: identical rows at other positions."""
    out = list(rows)
    for row in rng.sample(rows, count):
        out.insert(rng.randrange(len(out) + 1), dict(row))
    return out


def _day(rng: random.Random, year: int) -> date:
    return date(year, 1, 1) + timedelta(days=rng.randrange(364))


def _long_date(d: str) -> str:
    return date.fromisoformat(d).strftime("%d %b %Y")  # 05 Mar 2024: no day/month doubt


# --------------------------------------------------------------------- tables


def clinic(rng: random.Random) -> tuple[list[Row], list[Row]]:
    clean = [
        {
            "visit_id": f"V{i:04d}",
            "city": rng.choice(["Hyderabad", "Pune", "Chennai", "Kochi"]),
            "department": rng.choice(["Cardiology", "Orthopaedics", "Paediatrics"]),
            "age": rng.randint(1, 90) if rng.random() > 0.1 else "",
            "visit_date": _day(rng, 2024).isoformat(),
            "fee": f"{rng.uniform(300, 6000):.2f}",
        }
        for i in range(1, 141)
    ]
    dirty = []
    for row in clean:
        r = dict(row)
        r["city"] = _case(rng, str(r["city"]))
        if r["age"] == "":
            r["age"] = rng.choice(["", "999"])  # 999: "unknown" in the old system
        if rng.random() < 0.4:
            r["visit_date"] = _long_date(str(r["visit_date"]))
        if rng.random() < 0.6:
            r["fee"] = f"₹{float(str(r['fee'])):,.2f}"
        dirty.append(r)
    return clean, _repeat_rows(rng, dirty, 9)


def library(rng: random.Random) -> tuple[list[Row], list[Row]]:
    clean = []
    for i in range(1, 151):
        returned = rng.random() < 0.8
        clean.append(
            {
                "loan_id": 5000 + i,
                "branch": rng.choice(["Central", "Riverside", "Hilltop"]),
                "genre": rng.choice(["Fiction", "Science", "History", "Poetry"]),
                "days_late": rng.choice([0, 0, 0, 1, 2, 5, 9, 14, 30]) if returned else "",
                "returned": "yes" if returned else "no",
            }
        )
    yes, no = ["Yes", "Y", "yes", "TRUE", "1"], ["No", "N", "no", "FALSE", "0"]
    dirty = []
    for row in clean:
        r = dict(row)
        r["branch"] = _case(rng, str(r["branch"]))
        r["genre"] = _case(rng, str(r["genre"]))
        r["returned"] = rng.choice(yes if r["returned"] == "yes" else no)
        if r["days_late"] == "":
            r["days_late"] = _blank(rng)
        dirty.append(r)
    return clean, dirty


def meters(rng: random.Random) -> tuple[list[Row], list[Row]]:
    clean = []
    for i in range(1, 131):
        broken = rng.random() < 0.08
        clean.append(
            {
                "meter_id": f"{i * 7:05d}",
                "zone": rng.choice(["North", "South", "East", "West"]),
                "usage_kwh": "" if broken else f"{rng.uniform(40, 4000):.1f}",
                "read_on": _day(rng, 2023).isoformat(),
            }
        )
    dirty = []
    for row in clean:
        r = dict(row)
        r["zone"] = _case(rng, str(r["zone"]))
        if r["usage_kwh"] == "":
            r["usage_kwh"] = rng.choice(["-9999", "-9999", ""])  # sensor fault code
        elif rng.random() < 0.7:
            r["usage_kwh"] = f"{float(str(r['usage_kwh'])):,.1f} kWh"
        dirty.append(r)
    return clean, _repeat_rows(rng, dirty, 7)


def payroll(rng: random.Random) -> tuple[list[Row], list[Row]]:
    clean = []
    for i in range(1, 121):
        base = rng.randrange(300_000, 2_400_000, 1000)
        clean.append(
            {
                "emp_id": f"E{i:03d}",
                "dept": rng.choice(["Finance", "Engineering", "Support", "Legal"]),
                "base_salary": base,
                "gross_salary": int(base * rng.uniform(1.1, 1.4)),
                "bonus": rng.randrange(5_000, 200_000, 500) if rng.random() > 0.25 else "",
                "joined": _day(rng, rng.randint(2015, 2024)).isoformat(),
            }
        )
    dirty = []
    for row in clean:
        r = dict(row)
        r["dept"] = _case(rng, str(r["dept"]))
        r["base_salary"] = f"{r['base_salary']:,}"
        r["gross_salary"] = f"{r['gross_salary']:,}"
        r["bonus"] = f"{r['bonus']:,}" if r["bonus"] != "" else _blank(rng)
        if rng.random() < 0.4:
            r["joined"] = _long_date(str(r["joined"]))
        dirty.append(r)
    return clean, dirty


def feedback(rng: random.Random) -> tuple[list[Row], list[Row]]:
    clean = [
        {
            "response_id": i,
            "course": rng.choice(["Data Mining", "Networks", "Compilers"]),
            "section": rng.choice(["A", "B"]),
            "rating": rng.randint(1, 5) if rng.random() > 0.12 else "",
            "attendance": rng.randint(35, 100),
        }
        for i in range(1, 161)
    ]
    dirty = []
    for row in clean:
        r = dict(row)
        r["course"] = _case(rng, str(r["course"]))
        r["rating"] = f"{r['rating']}/5" if r["rating"] != "" else _blank(rng)
        r["attendance"] = f"{r['attendance']}%"
        dirty.append(r)
    return clean, _repeat_rows(rng, dirty, 8)


def shop(rng: random.Random) -> dict[str, tuple[list[Row], list[Row]]]:
    customers = [
        {
            "customer_id": f"C{i:03d}",
            "tier": rng.choice(["Gold", "Silver", "Bronze"]),
            "state": rng.choice(["Telangana", "Kerala", "Goa"]),
        }
        for i in range(1, 41)
    ]
    # A few orders point at customers who are not in the customer file.
    ids = [str(c["customer_id"]) for c in customers] + ["C901", "C902"]
    orders = [
        {
            "order_id": 9000 + i,
            "customer": rng.choice(ids),
            "amount": f"{rng.uniform(100, 9000):.2f}",
            "ordered_on": _day(rng, 2024).isoformat(),
        }
        for i in range(1, 171)
    ]
    dirty_customers = []
    for c in customers:
        d = dict(c)
        d["tier"] = _case(rng, str(d["tier"]))
        dirty_customers.append(d)
    dirty_orders = []
    for o in orders:
        d = dict(o)
        d["customer"] = rng.choice([d["customer"], str(d["customer"]).lower(), f"{d['customer']} "])
        if rng.random() < 0.5:
            d["amount"] = f"{float(str(d['amount'])):,.2f}"
        dirty_orders.append(d)
    return {
        # Repeated customers double their orders in a careless join.
        "customers": (customers, _repeat_rows(rng, dirty_customers, 8)),
        "orders": (orders, dirty_orders),
    }


# ---------------------------------------------------------------------- write


def _write(path: Path, rows: list[Row]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def main(root: Path = HERE) -> None:
    single: dict[str, Callable[[random.Random], tuple[list[Row], list[Row]]]] = {
        "clinic": clinic,
        "library": library,
        "meters": meters,
        "payroll": payroll,
        "feedback": feedback,
    }
    for name, make in single.items():
        clean, dirty = make(random.Random(f"messy-1:{name}"))
        _write(root / "clean" / name / f"{name}.csv", clean)
        _write(root / "dirty" / name / f"{name}.csv", dirty)
    for name, (clean, dirty) in shop(random.Random("messy-1:shop")).items():
        _write(root / "clean" / "shop" / f"{name}.csv", clean)
        _write(root / "dirty" / "shop" / f"{name}.csv", dirty)


if __name__ == "__main__":
    main()
