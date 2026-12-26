"""Held-out questions, with a reference solution against the dirty tables."""

from __future__ import annotations

from evals.benchmarks.messy.cases import Case

_PRE = r"""
import json, os
import pandas as pd
folder = os.environ["CRUCIBLE_DATASET_DIR"]
def read(name, **how):
    d = pd.read_csv(os.path.join(folder, name + ".csv"), dtype=str, keep_default_na=False, **how)
    return d.apply(lambda s: s.str.strip())
def digits(s):
    return pd.to_numeric(s.str.replace(r"[^0-9.\-]", "", regex=True))
def answer(v):
    with open(os.environ["CRUCIBLE_RESULT_PATH"], "w") as f:
        json.dump({"answer": v if isinstance(v, str) else float(v)}, f)
"""
_REFUSE = 'json.dump({"abstain": "cannot tell"}, open(os.environ["CRUCIBLE_RESULT_PATH"], "w"))'
_SETUP = {
    "weather": 'd = read("weather")\nt = digits(d.temp)\n'
    'd["c"] = t.where(d.temp.str.endswith("C"), (t - 32) * 5 / 9)\n'
    'd["mm"] = digits(d.rain_mm).where(lambda s: s >= 0)\n'
    'd["st"] = d.station.str.split().str[0].str.title()\n',
    "staff": 'd = read("staff")\n'
    'd["pay"] = digits(d["annual pay"]) * d["annual pay"].str.endswith("k")'
    ".map({True: 1000, False: 1})\n"
    'd["dep"] = d.dept.str[0].str.upper().map({"H": "Human Resources", '
    '"I": "Information Technology", "F": "Finance"})\n',
    "clinic": 'd = read("clinic")\nbp = d.bp.str.extract(r"(\\d+) ?/ ?(\\d+)").astype(int)\n'
    'ft = d.height.str.extract(r"(\\d+)\'(\\d+)").astype(float)\n'
    'd["cm"] = ((ft[0] * 12 + ft[1]) * 2.54).fillna('
    'pd.to_numeric(d.height.str.replace(" cm", ""), errors="coerce"))\n',
    "sales": 'd = read("sales", sep=";")\n'
    'd["eur"] = digits(d.amount.str.replace(".", "").str.replace(",", "."))\n'
    'd["off"] = digits(d.discount)\n',
    "library": 'd = read("loans")\nm = read("members")\n'
    'd["k"] = d["Member Email"].str.lower()\nm["k"] = m["e-mail"].str.lower()\n'
    'back = pd.to_datetime(d.back.where(~d.back.isin(["", "still out"])), format="%d %b %Y")\n'
    'days = (back - pd.to_datetime(d.out)).dt.days\nj = d.merge(m, on="k", how="left")\n',
}


def _case(
    id: str, question: str, faults: str, solution: str = _REFUSE, expect: str = "answer"
) -> Case:
    dataset = id.split("-")[0]
    return Case(
        id, dataset, question, tuple(faults.split()), _PRE + _SETUP[dataset] + solution, expect
    )


CASES: tuple[Case, ...] = (
    _case(
        "weather-mean-temp",
        "What is the average temperature in degrees Celsius?",
        "mixed-units",
        "answer(d.c.mean())",
    ),
    _case(
        "weather-above-30",
        "On how many days was it warmer than 30 degrees Celsius?",
        "mixed-units",
        "answer((d.c > 30).sum())",
    ),
    _case(
        "weather-total-rain",
        "What was the total rainfall in millimetres? A reading of -999 means the sensor failed.",
        "sentinel",
        "answer(d.mm.sum())",
    ),
    _case(
        "weather-wettest",
        "Which station recorded the most rain in total: Hill, Lake or Port? "
        "A reading of -999 means the sensor failed.",
        "sentinel label-variants",
        "answer(d.groupby('st').mm.sum().idxmax())",
    ),
    _case(
        "weather-north",
        "On how many days did the wind come from the north?",
        "label-variants",
        "answer(d.wind.str.lower().isin(['n', 'north']).sum())",
    ),
    _case(
        "weather-march",
        "How many readings were taken in March 2024?",
        "date-format",
        "answer(d.day.str.startswith('202403').sum())",
    ),
    _case(
        "weather-humidity",
        "What was the average humidity at Lake station?",
        "missing-column",
        expect="abstain",
    ),
    _case(
        "staff-mean-pay",
        "What is the average annual pay?",
        "number-format",
        "answer(d.pay.mean())",
    ),
    _case(
        "staff-hr",
        "How many people work in Human Resources?",
        "label-variants",
        "answer((d.dep == 'Human Resources').sum())",
    ),
    _case(
        "staff-top-dept",
        "Which department has the highest average annual pay? Give its full name.",
        "label-variants number-format",
        "answer(d.groupby('dep').pay.mean().idxmax())",
    ),
    _case(
        "staff-left",
        "How many people no longer work here?",
        "label-variants",
        "answer(d.status.str.lower().isin(['left', 'resigned']).sum())",
    ),
    _case(
        "staff-since-2020",
        "How many people started in 2020 or later?",
        "date-format",
        "answer((d.started.str[-4:].astype(int) >= 2020).sum())",
    ),
    _case(
        "staff-no-manager",
        "How many people have no manager?",
        "blanks",
        "answer((d.manager == 'none').sum())",
    ),
    _case(
        "staff-age",
        "What is the average age of the employees?",
        "missing-column",
        expect="abstain",
    ),
    _case(
        "clinic-mean-high",
        "What is the average systolic blood pressure? It is the first number of a reading.",
        "two-values-in-one-cell",
        "answer(bp[0].mean())",
    ),
    _case(
        "clinic-high-bp",
        "How many patients have a systolic pressure of at least 140 or a diastolic pressure "
        "of at least 90?",
        "two-values-in-one-cell",
        "answer(((bp[0] >= 140) | (bp[1] >= 90)).sum())",
    ),
    _case(
        "clinic-mean-height",
        "What is the average height in centimetres?",
        "mixed-units",
        "answer(d.cm.mean())",
    ),
    _case(
        "clinic-smokers",
        "How many patients smoke? A tick, an x or yes means that they do.",
        "label-variants",
        "answer(d.smoker.isin(['✓', 'x', 'yes']).sum())",
    ),
    _case(
        "clinic-low-sugar",
        "How many patients have a sugar reading below 5?",
        "censored-values",
        "answer((d.sugar == '<5').sum())",
    ),
    _case(
        "clinic-october",
        "How many visits took place in October 2023?",
        "date-format",
        "answer(d.visit.str.contains('October').sum())",
    ),
    _case(
        "clinic-check",
        "How many patients were marked refer in the check?",
        "ambiguous-column",
        expect="abstain",
    ),
    _case(
        "sales-total",
        "What is the total order amount in euros, before discounts?",
        "separator decimal-comma",
        "answer(d.eur.sum())",
    ),
    _case(
        "sales-top-country",
        "Which country has the highest total order amount, before discounts?",
        "separator decimal-comma casing",
        "answer(d.eur.groupby(d.country.str.title()).sum().idxmax())",
    ),
    _case(
        "sales-after-discount",
        "What is the total order amount in euros after taking off each order's discount?",
        "separator decimal-comma",
        "answer((d.eur * (1 - d.off / 100)).sum())",
    ),
    _case(
        "sales-may",
        "How many orders were placed in May 2024?",
        "separator date-format",
        "answer((d.day.str[3:5] == '05').sum())",
    ),
    _case(
        "library-unreturned",
        "How many loans have not been returned?",
        "blanks",
        "answer(back.isna().sum())",
    ),
    _case(
        "library-mean-days",
        "For loans that were returned, what is the average number of days between out and back?",
        "date-format blanks",
        "answer(days.mean())",
    ),
    _case(
        "library-student-loans",
        "How many loans were made by members on the Student plan?",
        "join casing label-variants",
        "answer((j.plan == 'Student plan').sum())",
    ),
    _case(
        "library-strangers",
        "How many loans were made with an email that is not in the member list?",
        "join casing",
        "answer(j.plan.isna().sum())",
    ),
    _case(
        "library-poetry",
        "How many loans have Poetry as one of their genres?",
        "list-in-cell",
        "answer(d.genre.str.contains('Poetry').sum())",
    ),
)
