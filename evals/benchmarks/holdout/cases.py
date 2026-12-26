"""Held-out questions, with a reference solution against the dirty tables."""

from __future__ import annotations

from evals.benchmarks.messy.cases import Case

_PRE = r"""
import json, os
import pandas as pd
folder = os.environ["CRUCIBLE_DATASET_DIR"]
def read(name):
    d = pd.read_csv(os.path.join(folder, name + ".csv"), dtype=str, keep_default_na=False)
    d.columns = d.columns.str.strip()
    return d.apply(lambda s: s.str.strip().str.replace(r"\s+", " ", regex=True))
def digits(s):
    return pd.to_numeric(s.str.replace(r"[^0-9.]", "", regex=True))
def answer(v):
    with open(os.environ["CRUCIBLE_RESULT_PATH"], "w") as f:
        json.dump({"answer": v if isinstance(v, str) else float(v)}, f)
"""
_REFUSE = 'json.dump({"abstain": "cannot tell"}, open(os.environ["CRUCIBLE_RESULT_PATH"], "w"))'
_SETUP = {
    "ledger": 'd = read("ledger")\nd = d[d.txn != "TOTAL"]\n'
    'd["amt"] = digits(d.amount) * d.amount.str.startswith("(").map({True: -1, False: 1})\n',
    "trips": 'd = read("trips")\n'
    'p = d.duration.str.extract(r"(?:(\\d+)h ?)?(\\d+)m").fillna(0).astype(int)\n'
    "d['mins'] = p[0] * 60 + p[1]\n"
    'd["km"] = digits(d.distance) / d.distance.str.endswith("km").map({True: 1, False: 1000})\n',
    "survey": 'd = read("survey")\nused = d.apps.str.lower().str.split(r"[,;/]", regex=True)'
    ".map(lambda v: {x.strip() for x in v})\n",
    "stock": 'd = read("stock").sort_values("updated").drop_duplicates("sku", keep="last")\n'
    'd["n"] = digits(d.qty)\n',
    "school": 'm = read("marks").merge(read("pupils").assign(n=lambda p: p["Pupil ID"].str[2:]'
    '.astype(int).astype(str)), left_on="pupil_no", right_on="n")\n'
    'm["code"] = m.subject_code.str.upper()\nm = m.merge(read("subjects"), on="code")\n'
    'm["v"] = pd.to_numeric(m.mark.str.replace("/100", "", regex=False), errors="coerce")\n',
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
        "ledger-net",
        "What is the net total of all transactions? Amounts in brackets are negative.",
        "total-row number-format",
        "answer(d.amt.sum())",
    ),
    _case(
        "ledger-refunds",
        "How many transactions have a negative amount? Amounts in brackets are negative.",
        "number-format",
        "answer((d.amt < 0).sum())",
    ),
    _case(
        "ledger-june",
        "How many transactions were posted in June 2023?",
        "date-format",
        "answer((pd.to_datetime(d.posted, dayfirst=True).dt.month == 6).sum())",
    ),
    _case(
        "ledger-top-account",
        "Which account has the highest net total? Amounts in brackets are negative.",
        "casing number-format total-row",
        "answer(d.amt.groupby(d.account.str.title()).sum().idxmax())",
    ),
    _case(
        "ledger-count", "How many transactions are in the ledger?", "total-row", "answer(len(d))"
    ),
    _case(
        "ledger-approver", "Who approved the largest transaction?", "unanswerable", expect="abstain"
    ),
    _case(
        "trips-total-km",
        "What is the total distance driven, in kilometres?",
        "mixed-units",
        "answer(d.km.sum())",
    ),
    _case(
        "trips-mean-minutes",
        "What is the average trip duration in minutes?",
        "duration",
        "answer(d.mins.mean())",
    ),
    _case(
        "trips-over-hour",
        "How many trips lasted more than one hour?",
        "duration",
        "answer((d.mins > 60).sum())",
    ),
    _case(
        "trips-best-driver",
        "Which driver has the best average rating? Skip trips without a rating.",
        "casing number-format blanks",
        'r = pd.to_numeric(d.rating.str.extract(r"([0-9.]+)")[0])\n'
        "answer(r.groupby(d.driver.str.title()).mean().idxmax())",
    ),
    _case("trips-fare", "What was the average fare per trip?", "unanswerable", expect="abstain"),
    _case(
        "survey-email",
        "How many respondents use Email?",
        "multi-value casing",
        'answer(used.map(lambda u: "email" in u).sum())',
    ),
    _case(
        "survey-mean-age",
        "What is the average age of the respondents?",
        "number-format",
        "answer(digits(d.age).mean())",
    ),
    _case(
        "survey-three-apps",
        "How many respondents use exactly three apps?",
        "multi-value",
        "answer((used.map(len) == 3).sum())",
    ),
    _case(
        "survey-low-band",
        "How many respondents are in the lowest income band?",
        "range",
        'answer((d.income_band == "0k-25k").sum())',
    ),
    _case(
        "survey-district",
        "How many respondents are from the Pune district?",
        "ambiguous-column",
        expect="abstain",
    ),
    _case(
        "stock-total",
        "What is the total quantity in stock? If a sku appears more than once, "
        "only its most recently updated row counts.",
        "conflicting-rows number-format",
        "answer(d.n.sum())",
    ),
    _case(
        "stock-empty-shelf",
        "What is the total quantity on shelf B2? If a sku appears more "
        "than once, only its most recently updated row counts.",
        "conflicting-rows number-format",
        'answer(d.n[d.shelf == "B2"].sum())',
    ),
    _case(
        "stock-largest",
        "Which sku has the largest quantity? If a sku appears more than once, "
        "only its most recently updated row counts. Give the sku exactly as in the file.",
        "conflicting-rows leading-zeros number-format",
        "answer(d.sku[d.n.idxmax()])",
    ),
    _case(
        "stock-supplier", "Which supplier provides the most skus?", "unanswerable", expect="abstain"
    ),
    _case(
        "school-physics-mean",
        "What is the average mark in Physics, leaving out absent pupils?",
        "join number-format blanks",
        'answer(m.v[m.subject == "Physics"].mean())',
    ),
    _case(
        "school-top-house",
        "Which house has the highest average mark over all subjects, leaving out absences?",
        "join key-format casing number-format blanks",
        "answer(m.v.groupby(m.House.str.title()).mean().idxmax())",
    ),
    _case(
        "school-absent",
        "How many exam entries have no mark because the pupil was absent or the mark is blank?",
        "blanks",
        "answer(m.v.isna().sum())",
    ),
    _case(
        "school-year10-history",
        "How many Year 10 pupils scored 60 or more in History?",
        "join key-format number-format",
        'answer(((m.Year == "Year 10") & (m.subject == "History") & (m.v >= 60)).sum())',
    ),
)
