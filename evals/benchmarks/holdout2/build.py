"""Generate the second held-out messy benchmark.

    uv run python -m evals.benchmarks.holdout2.build

The first held-out set was studied to improve the free-form agent, so it no
longer measures anything unseen. This one was written after those fixes and
before any run on it. The same rule holds: once the agent is changed because of
a result here, a new set is needed.
"""

from __future__ import annotations

import csv
import random
from datetime import date, timedelta
from pathlib import Path

from evals.benchmarks.messy.build import Row, _write

HERE = Path(__file__).resolve().parent


def _day(rng: random.Random, year: int) -> date:
    return date(year, 1, 1) + timedelta(days=rng.randrange(364))


def weather(rng: random.Random) -> tuple[list[Row], list[Row]]:
    """Temperatures in C or F, -999 for a failed sensor, compass words."""
    clean, dirty = [], []
    winds = {"N": "North", "S": "South", "E": "East", "W": "West"}
    for i in range(150):
        tenths = rng.randrange(-50, 420)
        rain = rng.randrange(0, 80) if rng.random() > 0.1 else ""
        wind = rng.choice(list(winds))
        station = rng.choice(["Hill", "Lake", "Port"])
        day = date(2024, 1, 1) + timedelta(days=i)
        row: Row = {
            "day": day.isoformat(),
            "station": station,
            "celsius": tenths / 10,
            "rain_mm": rain,
            "wind": wind,
        }
        clean.append(row)
        fahrenheit = tenths / 10 * 9 / 5 + 32
        dirty.append(
            {
                "day": day.strftime("%Y%m%d"),
                "station": rng.choice([station, f"{station} Station", station.upper()]),
                "temp": f"{tenths / 10}°C" if rng.random() < 0.6 else f"{fahrenheit:.2f}°F",
                "rain_mm": rain if rain != "" else -999,
                "wind": rng.choice([wind, winds[wind], winds[wind].lower()]),
            }
        )
    return clean, dirty


def staff(rng: random.Random) -> tuple[list[Row], list[Row]]:
    """Pay as "55k" or "55,000", months as "Mar 2021", abbreviated departments."""
    clean, dirty = [], []
    names = {"Human Resources": "HR", "Information Technology": "IT", "Finance": "Fin."}
    for i in range(1, 101):
        dept = rng.choice(list(names))
        pay = rng.randrange(30, 180) * 1000
        start = _day(rng, rng.randrange(2015, 2024)).replace(day=1)
        left = rng.random() < 0.2
        manager = rng.randrange(1, 11) if i > 10 else ""
        row: Row = {
            "emp": i,
            "dept": dept,
            "pay": pay,
            "start": start.isoformat(),
            "left": int(left),
            "manager": manager,
        }
        clean.append(row)
        dirty.append(
            {
                "emp": f"E{i:03d}",
                "dept": rng.choice([dept, names[dept], names[dept].lower()]),
                "annual pay": rng.choice([f"{pay // 1000}k", f"{pay:,}", f"${pay}"]),
                "started": start.strftime(rng.choice(["%b %Y", "%m/%Y", "%B %Y"])),
                "status": rng.choice(["Left", "left", "Resigned"])
                if left
                else rng.choice(["Active", "active", "ACTIVE "]),
                "manager": f"E{int(str(manager)):03d}" if manager != "" else "none",
            }
        )
    return clean, dirty


def clinic(rng: random.Random) -> tuple[list[Row], list[Row]]:
    """Blood pressure as "120/80", height in cm or feet, "<5" readings, ticks."""
    clean, dirty = [], []
    for i in range(1, 121):
        high, low = rng.randrange(100, 175), rng.randrange(60, 99)
        inches = rng.randrange(58, 77)
        sugar = rng.randrange(3, 15)
        smoker = rng.random() < 0.3
        visit = _day(rng, 2023)
        row: Row = {
            "patient": i,
            "high": high,
            "low": low,
            "inches": inches,
            "sugar": sugar if sugar >= 5 else "",
            "smoker": int(smoker),
            "visit": visit.isoformat(),
        }
        clean.append(row)
        feet = f"{inches // 12}'{inches % 12}\""
        dirty.append(
            {
                "patient": i,
                "bp": f"{high}/{low}" if rng.random() < 0.8 else f"{high} / {low} mmHg",
                "height": feet if rng.random() < 0.5 else f"{inches * 2.54:.2f} cm",
                "sugar": sugar if sugar >= 5 else "<5",
                "smoker": rng.choice(["✓", "x", "yes"]) if smoker else rng.choice(["", "no", "-"]),
                "visit": f"{visit:%a}, {visit.day} {visit:%B %Y}",
                "first_check": rng.choice(["ok", "refer"]),
                "second_check": rng.choice(["ok", "refer"]),
            }
        )
    return clean, dirty


def sales(rng: random.Random) -> tuple[list[Row], list[Row]]:
    """A European export: semicolons, decimal commas, dots between thousands."""
    clean, dirty = [], []
    for i in range(1, 111):
        cents = rng.randrange(500, 900_000)
        day = _day(rng, 2024)
        country = rng.choice(["Germany", "France", "Spain"])
        discount = rng.choice([0, 5, 10, 15])
        row: Row = {
            "order": i,
            "day": day.isoformat(),
            "country": country,
            "cents": cents,
            "discount": discount,
        }
        clean.append(row)
        shown = f"{cents / 100:,.2f}".translate(str.maketrans(",.", ".,"))
        dirty.append(
            {
                "order": i,
                "day": day.strftime("%d.%m.%Y"),
                "country": rng.choice([country, country.upper()]),
                "amount": f"{shown} €",
                "discount": f"{discount} %",
            }
        )
    return clean, dirty


def library(rng: random.Random) -> dict[str, tuple[list[Row], list[Row]]]:
    """Two files. Emails as keys in mixed case, unreturned loans, unknown members."""
    first = ["asha", "ben", "chen", "dina", "eli", "farah", "gita", "hugo", "ines", "jon"]
    emails = [f"{f}.{s}@mail.test" for f in first for s in ("rao", "lee", "cruz", "khan")]
    members: list[Row] = [
        {"email": e, "plan": rng.choice(["Basic", "Plus", "Student"])} for e in emails
    ]
    loans: list[Row] = []
    dirty_loans: list[Row] = []
    for i in range(1, 161):
        email = rng.choice(emails) if rng.random() > 0.06 else f"guest{i}@mail.test"
        out = _day(rng, 2023)
        kept = rng.randrange(1, 40) if rng.random() > 0.15 else ""
        genres = sorted(rng.sample(["Crime", "Poetry", "Science", "Travel"], rng.randint(1, 2)))
        loans.append(
            {"loan": i, "email": email, "days": kept, "genres": "|".join(genres), "out": out}
        )
        back = out + timedelta(days=int(str(kept))) if kept != "" else None
        dirty_loans.append(
            {
                "loan": i,
                "Member Email": rng.choice([email, email.upper(), f" {email}"]),
                "out": out.isoformat(),
                "back": back.strftime("%d %b %Y") if back else rng.choice(["", "still out"]),
                "genre": rng.choice([" & ", ", "]).join(genres),
            }
        )
    dirty_members: list[Row] = [
        {"e-mail": str(m["email"]).title(), "plan": f"{m['plan']} plan"} for m in members
    ]
    return {"members": (members, dirty_members), "loans": (loans, dirty_loans)}


def _write_european(path: Path, rows: list[Row]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, list(rows[0]), delimiter=";", lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def main(root: Path = HERE) -> None:
    for name, make in {"weather": weather, "staff": staff, "clinic": clinic}.items():
        clean, dirty = make(random.Random(f"holdout-2:{name}"))
        _write(root / "clean" / name / f"{name}.csv", clean)
        _write(root / "dirty" / name / f"{name}.csv", dirty)
    clean, dirty = sales(random.Random("holdout-2:sales"))
    _write(root / "clean" / "sales" / "sales.csv", clean)
    _write_european(root / "dirty" / "sales" / "sales.csv", dirty)
    for name, (clean, dirty) in library(random.Random("holdout-2:library")).items():
        _write(root / "clean" / "library" / f"{name}.csv", clean)
        _write(root / "dirty" / "library" / f"{name}.csv", dirty)


if __name__ == "__main__":
    main()
