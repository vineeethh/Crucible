"""Generate the held-out messy benchmark: new tables and mostly new faults.

    uv run python -m evals.benchmarks.holdout.build

Written after the free-form agent was finished (commit "add free-form plans"),
to test it on faults it was not built around. Do not tune the agent on it: once
that happens it measures nothing, and a new one is needed.
"""

from __future__ import annotations

import random
from datetime import date, timedelta
from pathlib import Path

from evals.benchmarks.messy.build import Row, _write

HERE = Path(__file__).resolve().parent


def _style(rng: random.Random, text: str) -> str:
    return rng.choice([text, text, text.upper(), text.replace(" ", "  "), f"{text} "])


def _day(rng: random.Random, year: int) -> date:
    return date(year, 1, 1) + timedelta(days=rng.randrange(364))


def _indian(value: int) -> str:
    """12345678 -> 1,23,45,678."""
    text = str(value)
    head, tail = text[:-3], text[-3:]
    parts = []
    while head:
        parts.insert(0, head[-2:])
        head = head[:-2]
    return ",".join([*parts, tail])


def ledger(rng: random.Random) -> tuple[list[Row], list[Row]]:
    """Bracketed negatives, day/month dates, and a TOTAL row inside the data."""
    clean = [
        {
            "txn": f"T{i:04d}",
            "posted": _day(rng, 2023).isoformat(),
            "account": rng.choice(["Travel", "Office Supplies", "Consulting"]),
            "amount": rng.choice([1, 1, 1, -1]) * rng.randrange(1_000, 900_000),
        }
        for i in range(1, 131)
    ]
    dirty: list[Row] = []
    for r in clean:
        amount = int(str(r["amount"]))
        shown = f"({_indian(-amount)})" if amount < 0 else _indian(amount)
        posted = date.fromisoformat(str(r["posted"])).strftime("%d/%m/%Y")
        dirty.append(
            {**r, "posted": posted, "account": _style(rng, str(r["account"])), "amount": shown}
        )
    total = sum(int(str(r["amount"])) for r in clean)
    dirty.append({"txn": "TOTAL", "posted": "", "account": "", "amount": _indian(total)})
    return clean, dirty


def trips(rng: random.Random) -> tuple[list[Row], list[Row]]:
    """Durations as "1h 20m", distances in km or m, ratings as "4.5 stars"."""
    clean, dirty = [], []
    for i in range(1, 121):
        minutes, metres = rng.randrange(5, 240), rng.randrange(400, 60_000, 100)
        rating = round(rng.uniform(2, 5), 1) if rng.random() > 0.15 else ""
        row: Row = {
            "trip": i,
            "driver": rng.choice(["Asha Rao", "Vikram Das", "Meena Iyer"]),
            "minutes": minutes,
            "metres": metres,
            "rating": rating,
        }
        clean.append(row)
        h, m = divmod(minutes, 60)
        dirty.append(
            {
                "trip": i,
                "driver": _style(rng, str(row["driver"])),
                "duration": f"{h}h {m}m" if h else f"{m}m",
                "distance": f"{metres / 1000:.1f} km" if rng.random() < 0.7 else f"{metres} m",
                "rating": f"{rating} stars" if rating != "" else rng.choice(["", "not rated"]),
            }
        )
    return clean, dirty


def survey(rng: random.Random) -> tuple[list[Row], list[Row]]:
    """Several choices in one cell, income in bands, age as text or a number."""
    clean, dirty = [], []
    apps = ["Maps", "Music", "Email", "Camera"]
    for i in range(1, 141):
        used = sorted(rng.sample(apps, rng.randint(1, 3)))
        low = rng.choice([0, 25, 50, 75])
        age = rng.randint(18, 70)
        clean.append(
            {"resp": i, "age": age, "apps": "|".join(used), "band_low": low, "city": "Pune"}
        )
        sep = rng.choice([", ", ";", " / "])
        dirty.append(
            {
                "resp": i,
                "age": rng.choice([str(age), f"{age} yrs", f"{age} years"]),
                "apps": sep.join(rng.choice([a, a.lower()]) for a in used),
                "income_band": f"{low}k-{low + 25}k",
                "home_district": rng.choice(["Pune", "Nashik"]),
                "work_district": rng.choice(["Pune", "Nashik"]),
            }
        )
    return clean, dirty


def stock(rng: random.Random) -> tuple[list[Row], list[Row]]:
    """Corrected records: the same sku twice, where the later update counts."""
    clean, dirty = [], []
    for i in range(1, 91):
        qty = rng.randrange(0, 500)
        first = _day(rng, 2022)
        row: Row = {
            "sku": f"{i * 11:06d}",
            "shelf": rng.choice(["A1", "B2", "C3"]),
            "qty": qty,
            "updated": (first + timedelta(days=30)).isoformat(),
        }
        clean.append(row)
        dirty.append({**row, "qty": rng.choice([str(qty), f"{qty} pcs"])})
        if rng.random() < 0.3:
            stale = {**row, "qty": str(rng.randrange(0, 500)), "updated": first.isoformat()}
            dirty.insert(rng.randrange(len(dirty) + 1), stale)
    return clean, dirty


def school(rng: random.Random) -> dict[str, tuple[list[Row], list[Row]]]:
    """Three files. Keys written differently: "S-012" against "12"."""
    pupils = [
        {"pupil": i, "house": rng.choice(["Red", "Blue", "Green"]), "year": rng.choice([9, 10, 11])}
        for i in range(1, 61)
    ]
    subjects = [
        {"code": "MA", "subject": "Mathematics"},
        {"code": "PH", "subject": "Physics"},
        {"code": "HI", "subject": "History"},
    ]
    marks = [
        {
            "pupil": p["pupil"],
            "code": s["code"],
            "mark": rng.randint(20, 100) if rng.random() > 0.1 else "",
        }
        for p in pupils
        for s in subjects
    ]
    dirty_pupils = [
        {
            "Pupil ID": f"S-{int(str(p['pupil'])):03d}",
            "House ": _style(rng, str(p["house"])),
            "Year": f"Year {p['year']}",
        }
        for p in pupils
    ]
    dirty_marks = [
        {
            "pupil_no": m["pupil"],
            "subject_code": rng.choice([str(m["code"]), str(m["code"]).lower()]),
            "mark": f"{m['mark']}/100" if m["mark"] != "" else rng.choice(["absent", "ABS", ""]),
        }
        for m in marks
    ]
    return {
        "pupils": (pupils, dirty_pupils),
        "subjects": (subjects, list(subjects)),
        "marks": (marks, dirty_marks),
    }


def main(root: Path = HERE) -> None:
    for name, make in {"ledger": ledger, "trips": trips, "survey": survey, "stock": stock}.items():
        clean, dirty = make(random.Random(f"holdout-1:{name}"))
        _write(root / "clean" / name / f"{name}.csv", clean)
        _write(root / "dirty" / name / f"{name}.csv", dirty)
    for name, (clean, dirty) in school(random.Random("holdout-1:school")).items():
        _write(root / "clean" / "school" / f"{name}.csv", clean)
        _write(root / "dirty" / "school" / f"{name}.csv", dirty)


if __name__ == "__main__":
    main()
