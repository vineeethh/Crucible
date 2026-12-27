"""The cleaning toolkit, run where it is used: inside the sandbox."""

from __future__ import annotations

import polars as pl
import pytest

from crucible.agent import free_form
from crucible.agent.csv_text import name_columns_like_pandas
from crucible.agent.value_notes import shape_of
from tests.sandbox.conftest import requires_sandbox

pytestmark = [pytest.mark.sandbox, requires_sandbox]


def _value(run_program, body: str, dataset: bytes = b"a\n1\n"):  # type: ignore[no-untyped-def]
    result = run_program(free_form.program_source(body), dataset=dataset)
    assert result.ok, result.stderr
    return result.result


def test_numbers(run_program) -> None:  # type: ignore[no-untyped-def]
    body = """
good = ["₹1,200.50", "1,00,000", "-5", "(300)", "85%", " 7 "]
s = lambda v, n: number(pd.Series(v, name=n)).tolist()
out = {"good": [s([g], "g")[0] for g in good], "unit": s(["1,234.5 kWh", "10 kWh", "3"], "u"),
       "bad": s(["1,5", "4/5", "2k", "abc", "N/A", "8"], "bad"), "mixed": s(["5 kg", "5 g"], "mixed")}
answer(out)
"""
    r = _value(run_program, body)
    assert r["value"] == {
        "good": [1200.5, 100000.0, -5.0, -300.0, 85.0, 7.0],
        "unit": [1234.5, 10.0, 3.0],
        "bad": [None, None, None, None, None, 8.0],
        "mixed": [None, None],
    }
    assert {(x["column"], x["lost"], x["of"]) for x in r["data_loss"]} == {
        ("bad", 4, 5),
        ("mixed", 2, 2),
    }


def test_dates(run_program) -> None:  # type: ignore[no-untyped-def]
    body = """
f = lambda v, n: [str(d)[:10] for d in date(pd.Series(v, name=n))]
answer({"mixed": f(["2024-03-07", "07 Apr 2024", "Mar 5, 2024"], "a"),
        "day_first": f(["03/04/2024", "25/12/2024"], "b"),
        "unclear": f(["03/04/2024"], "c")})
"""
    r = _value(run_program, body)
    assert r["value"] == {
        "mixed": ["2024-03-07", "2024-04-07", "2024-03-05"],
        "day_first": ["2024-04-03", "2024-12-25"],
        "unclear": ["NaT"],
    }
    assert [x["column"] for x in r["data_loss"]] == ["c"]


def test_load_and_labels(run_program) -> None:  # type: ignore[no-untyped-def]
    data = b"id,city,n,ok\n007,Pune,1,Y\n008, PUNE ,-,no\n009,Goa,3,TRUE\n"
    body = """
d = load()
answer({"id": d.id.tolist(), "kinds": tidy(d.city).nunique(), "pune": int(match(d.city, "pune").sum()),
        "n": d.n.sum(), "blank": int(d.n.isna().sum()), "ok": yes_no(d.ok).tolist(),
        "none": int(match(d.city, "Delhi").sum())}, columns=["id"])
"""
    r = _value(run_program, body, data)
    assert r["value"] == {
        "id": ["007", "008", "009"],
        "kinds": 2,
        "pune": 2,
        "n": 4,
        "blank": 1,
        "ok": [1, 0, 1],
        "none": 0,
    }
    assert r["no_match"] == ["city"]


def test_join(run_program) -> None:  # type: ignore[no-untyped-def]
    body = """
a = pd.DataFrame({"k": ["c1", "C1 ", "c2", "c9"], "v": [1, 2, 3, 4]})
b = pd.DataFrame({"key": ["C1", "C1", "C2"], "t": ["x", "x", "y"]})
j = join(a, b, "k", "key")
try:
    join(a, pd.DataFrame({"key": ["C1", "C1"], "t": ["x", "z"]}), "k", "key")
    refused = False
except ValueError:
    refused = True
answer([len(j), int(j.v.sum()), int((~is_in(a.k, b.key)).sum()), refused])
"""
    r = _value(run_program, body)
    assert r["value"] == [3, 6, 1, True]
    assert r["joined_rows"] == 3


def test_silent_coercion_by_pandas_is_reported(run_program) -> None:  # type: ignore[no-untyped-def]
    body = """
d = pd.read_csv(os.environ["CRUCIBLE_DATASET_PATH"]) if False else load()
answer(pd.to_numeric(d.fee, errors="coerce").sum())
"""
    r = _value(run_program, body, 'fee\n"₹1,200.50"\n5\n'.encode())
    assert r["value"] == 5
    assert r["data_loss"] == [{"column": "fee", "lost": 1, "of": 2, "shapes": ["₹9,999.9"]}]


def test_ignored_values_are_reported(run_program) -> None:  # type: ignore[no-untyped-def]
    body = """
pay = pd.Series(["10", "20", "3 to 4", "unknown", None], name="pay")
answer(number(pay, ignore=[shape_of("3 to 4"), "a"]).sum())
"""
    r = _value(run_program, body)
    assert (r["value"], r["data_loss"]) == (30, [])
    assert r["ignored"] == [
        {"column": "pay", "left_out": 2, "of": 4, "shapes": ["9 a 9", "a"], "with_digits": 1}
    ]


def test_decline(run_program) -> None:  # type: ignore[no-untyped-def]
    assert _value(run_program, "decline('no such column')\n")["declined"] == "no such column"


def test_shapes_agree_with_the_host(run_program) -> None:  # type: ignore[no-untyped-def]
    texts = [
        "39k",
        "-3.5 °F",
        "Rs. 40",
        "EUR 5",
        "12B",
        "2 h 5 min",
        "₹4,131.06",
        "1,234.5 kWh",
        "07 Apr 2024",
        "a-B 12345",
        "4/5",
    ]
    r = _value(run_program, f"answer([shape_of(t) for t in {texts!r}])\n")
    assert r["value"] == [shape_of(t) for t in texts]


def test_join_matches_keys_written_differently_only_when_unambiguous(run_program) -> None:  # type: ignore[no-untyped-def]
    body = """
a = pd.DataFrame({"k": [1, 2, 2, 3], "v": [1, 2, 3, 4]})
j = join(a, pd.DataFrame({"key": ["S-001", "S-002", "S-003"], "t": ["x", "y", "z"]}), "k", "key")
try:
    join(a, pd.DataFrame({"key": ["S-1", "T-1", "S-2"], "t": ["x", "y", "z"]}), "k", "key")
    refused = False
except ValueError:
    refused = True
answer([len(j), refused])
"""
    r = _value(run_program, body)
    assert r["value"] == [4, True]
    assert r["keys_by_number"] == ["k", "key"]


def test_duration_and_units(run_program) -> None:  # type: ignore[no-untyped-def]
    body = """
t = duration(pd.Series(["1h 20m", "45 min", "2 hours", "01:30", None]))
w = number(pd.Series(["2 kg", "500 g", "1,000 g"], name="w"), units={"kg": 1000, "g": 1})
answer([t.sum(), w.sum()])
"""
    r = _value(run_program, body)
    assert r["value"] == [335, 3500]
    assert r["data_loss"] == []


@pytest.mark.parametrize(
    "raw", [b"\xef\xbb\xbfT,,,x,x\n1,2,3,4,5\n", b'"a\nb",a,a,a.1\n1,2,3,4\n', b"a,b\n1,2\n"]
)
def test_the_profile_uses_the_column_names_load_gives(run_program, raw: bytes) -> None:  # type: ignore[no-untyped-def]
    names = _value(run_program, "answer(list(load().columns))\n", raw)["value"]
    assert pl.read_csv(name_columns_like_pandas(raw)).columns == names


def test_statistics_libraries_run_within_the_limits(run_program) -> None:  # type: ignore[no-untyped-def]
    r = _value(
        run_program,
        "from scipy import stats\n"
        "from sklearn.linear_model import LogisticRegression\n"
        "x = pd.DataFrame({'x': range(40)})\n"
        "model = LogisticRegression().fit(x, x.x >= 20)\n"
        "answer([float(stats.pearsonr(x.x, x.x)[0]), float(model.score(x, x.x >= 20))])",
    )
    assert r["value"] == pytest.approx([1.0, 1.0])
