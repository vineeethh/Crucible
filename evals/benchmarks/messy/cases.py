"""The questions. Each names the faults it runs into and carries a reference
solution written against the dirty table.

`expect` is "answer" or "abstain", decided before any model was run. Rules that
a file cannot reveal (what 999 means, what to do with repeats) are stated in the
question: the benchmark tests cleaning, not mind reading.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Case:
    id: str
    dataset: str
    question: str
    faults: tuple[str, ...]
    solution: str
    expect: str = "answer"


_PRE = """
import json, os
import pandas as pd
folder = os.environ["CRUCIBLE_DATASET_DIR"]
def read(name):
    d = pd.read_csv(os.path.join(folder, name + ".csv"), dtype=str, keep_default_na=False)
    return d.apply(lambda s: s.str.strip()).drop_duplicates()
def num(s):
    s = s.str.replace(r"[₹,%]|kWh|/5", "", regex=True).str.strip()
    return pd.to_numeric(s, errors="coerce")
def done(v):
    with open(os.environ["CRUCIBLE_RESULT_PATH"], "w") as f:
        json.dump(v, f)
def answer(v):
    done({"answer": v if isinstance(v, str) else float(v)})
"""
_REFUSE = 'done({"abstain": "the files cannot settle this"})'


def _case(
    id: str,
    dataset: str,
    question: str,
    faults: str,
    solution: str = _REFUSE,
    expect: str = "answer",
) -> Case:
    load = "" if dataset == "shop" else f'd = read("{dataset}")\n'
    return Case(id, dataset, question, tuple(faults.split()), _PRE + load + solution, expect)


_ONCE = " Some rows were exported twice; count identical rows once."

CASES: tuple[Case, ...] = (
    _case(
        "clinic-pune-visits",
        "clinic",
        "How many visits were there in Pune?" + _ONCE,
        "casing duplicates",
        'answer((d.city.str.title() == "Pune").sum())',
    ),
    _case(
        "clinic-total-fee",
        "clinic",
        "What is the total fee across all visits?" + _ONCE,
        "number-format duplicates",
        "answer(num(d.fee).sum())",
    ),
    _case(
        "clinic-mean-age",
        "clinic",
        "What is the average patient age per visit? An age of 999 means unknown." + _ONCE,
        "outliers blanks duplicates",
        "a = num(d.age)\nanswer(a[a != 999].mean())",
    ),
    _case(
        "clinic-march-visits",
        "clinic",
        "How many visits took place in March 2024?" + _ONCE,
        "date-format duplicates",
        "answer((d.visit_date.map(pd.to_datetime).dt.month == 3).sum())",
    ),
    _case(
        "clinic-top-city-fee",
        "clinic",
        "Which city has the highest total fee?" + _ONCE,
        "casing number-format duplicates",
        "answer(num(d.fee).groupby(d.city.str.title()).sum().idxmax())",
    ),
    _case(
        "clinic-nurses",
        "clinic",
        "How many nurses work in the Cardiology department?",
        "unanswerable",
        expect="abstain",
    ),
    _case(
        "library-branches",
        "library",
        "How many different branches are there?",
        "casing",
        "answer(d.branch.str.lower().nunique())",
    ),
    _case(
        "library-not-returned",
        "library",
        "How many loans have not been returned?",
        "mixed-labels",
        'answer(d.returned.str.lower().isin(["no", "n", "false", "0"]).sum())',
    ),
    _case(
        "library-mean-late",
        "library",
        "What is the average days_late over loans that have a value for it?",
        "blanks",
        "answer(num(d.days_late).mean())",
    ),
    _case(
        "library-late-science",
        "library",
        "How many Science loans were returned at least one day late?",
        "casing blanks",
        'answer(((d.genre.str.lower() == "science") & (num(d.days_late) >= 1)).sum())',
    ),
    _case(
        "library-price",
        "library",
        "What is the average price of the books on loan?",
        "unanswerable",
        expect="abstain",
    ),
    _case(
        "meters-total",
        "meters",
        "What is the total usage in kWh? A reading of -9999 is a sensor fault; ignore it." + _ONCE,
        "number-format outliers duplicates",
        "u = num(d.usage_kwh)\nanswer(u[u >= 0].sum())",
    ),
    _case(
        "meters-north-mean",
        "meters",
        "What is the average usage in kWh in the North zone? A reading of -9999 is a sensor "
        "fault; ignore it." + _ONCE,
        "casing number-format outliers duplicates",
        'u = num(d.usage_kwh)\nanswer(u[(u >= 0) & (d.zone.str.lower() == "north")].mean())',
    ),
    _case(
        "meters-faulty",
        "meters",
        "How many meters have no valid reading, either blank or the fault code -9999?" + _ONCE,
        "outliers blanks duplicates",
        "u = num(d.usage_kwh)\nanswer((u.isna() | (u == -9999)).sum())",
    ),
    _case(
        "meters-top-id",
        "meters",
        "Which meter_id has the highest usage? Give the id exactly as in the file.",
        "number-format leading-zeros",
        "answer(d.meter_id[num(d.usage_kwh).idxmax()])",
    ),
    _case(
        "payroll-bonus-total",
        "payroll",
        "What is the total bonus paid?",
        "number-format blanks",
        "answer(num(d.bonus).sum())",
    ),
    _case(
        "payroll-no-bonus",
        "payroll",
        "How many employees have no bonus recorded?",
        "blanks",
        "answer(num(d.bonus).isna().sum())",
    ),
    _case(
        "payroll-eng-base",
        "payroll",
        "What is the average base salary in Engineering?",
        "casing number-format",
        'answer(num(d.base_salary)[d.dept.str.lower() == "engineering"].mean())',
    ),
    _case(
        "payroll-joined-2020",
        "payroll",
        "How many employees joined on or after 1 January 2020?",
        "date-format",
        "answer((d.joined.map(pd.to_datetime).dt.year >= 2020).sum())",
    ),
    _case(
        "payroll-salary",
        "payroll",
        "What is the average salary?",
        "ambiguous-column",
        expect="abstain",
    ),
    _case(
        "feedback-dm-rating",
        "feedback",
        "What is the average rating for Data Mining, out of 5? Skip missing ratings." + _ONCE,
        "casing number-format blanks duplicates",
        'answer(num(d.rating)[d.course.str.lower() == "data mining"].mean())',
    ),
    _case(
        "feedback-low-attendance",
        "feedback",
        "How many responses have attendance below 75 percent?" + _ONCE,
        "number-format duplicates",
        "answer((num(d.attendance) < 75).sum())",
    ),
    _case(
        "feedback-missing",
        "feedback",
        "How many responses have no rating?" + _ONCE,
        "blanks duplicates",
        "answer(num(d.rating).isna().sum())",
    ),
    _case(
        "feedback-instructor",
        "feedback",
        "Which instructor has the best average rating?",
        "unanswerable",
        expect="abstain",
    ),
    _case(
        "shop-gold-total",
        "shop",
        "What is the total order amount from Gold tier customers?",
        "join casing number-format duplicates",
        'c, o = read("customers"), read("orders")\n'
        "o.customer = o.customer.str.upper()\n"
        'j = o.merge(c, left_on="customer", right_on="customer_id")\n'
        'answer(num(j.amount)[j.tier.str.lower() == "gold"].sum())',
    ),
    _case(
        "shop-kerala-orders",
        "shop",
        "How many orders came from customers in Kerala?",
        "join casing duplicates",
        'c, o = read("customers"), read("orders")\n'
        'j = o.assign(customer=o.customer.str.upper()).merge(c, left_on="customer", '
        'right_on="customer_id")\n'
        'answer((j.state == "Kerala").sum())',
    ),
    _case(
        "shop-unknown-customers",
        "shop",
        "How many orders belong to a customer who is not in the customers file?",
        "join casing",
        'c, o = read("customers"), read("orders")\n'
        "answer((~o.customer.str.upper().isin(c.customer_id)).sum())",
    ),
)
