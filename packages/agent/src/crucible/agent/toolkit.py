"""Cleaning helpers placed in front of a free-form program in the sandbox.

This file is never imported by the platform: its text is prepended to the
model's code (see `free_form.program_source`). It knows common ways a value is
written, never what a column means.

Its second job is to keep count. Turning text into numbers with "coerce" drops
whatever does not parse without a word, and the total is then quietly wrong.
Everything dropped here, or by pandas' own to_numeric/to_datetime, is reported
with the result so the host can refuse the answer.
"""

import json as _json
import os as _os
import re as _re

import numpy as np
import pandas as pd

_DIR = _os.environ["CRUCIBLE_DATASET_DIR"]
_OUT = _os.environ["CRUCIBLE_RESULT_PATH"]
_MISSING = {"", "-", "--", "?", "n/a", "na", "nan", "null", "none", "nil", "#n/a"}
_loss: dict = {}
_ignored: dict = {}
_facts: dict = {"no_match": []}


_UNITS = set(
    [
        "k",
        "m",
        "mn",
        "bn",
        "l",
        "lac",
        "lakh",
        "lakhs",
        "cr",
        "crore",
        "crores",
        "thousand",
        "million",
        "billion",
        "h",
        "hr",
        "hrs",
        "hour",
        "hours",
        "min",
        "mins",
        "minute",
        "minutes",
        "s",
        "sec",
        "secs",
        "second",
        "seconds",
        "d",
        "day",
        "days",
        "week",
        "weeks",
        "month",
        "months",
        "year",
        "years",
        "yr",
        "yrs",
        "am",
        "pm",
        "mg",
        "g",
        "kg",
        "lb",
        "lbs",
        "oz",
        "mm",
        "cm",
        "km",
        "ft",
        "in",
        "mi",
        "ml",
        "kw",
        "kwh",
        "mwh",
        "wh",
    ]
)


def _is_unit(m):
    word, before = m[0].casefold(), m.string[: m.start()].rstrip()[-1:]
    after = m.string[m.end() :].lstrip(" .")[:1]
    return (
        (word in _UNITS and before == "9")
        or (word in ("c", "f") and before == "°")
        or (word in {"usd", "eur", "gbp", "inr", "jpy", "rs"} and "9" in (before, after))
    )


def shape_of(text):
    """The look of a value with its content hidden: "₹1,250.00" -> "₹9,999.9"."""
    text = _re.sub(r"\d{1,3}(?:,\d{2,3})+", "\0", str(text).strip())
    text = _re.sub(r"\d{4}(?!\d)", "\1", text)
    text = _re.sub(r"\d+", "9", text).replace("\0", "9,999").replace("\1", "9999")
    text = _re.sub(
        r"[^\W\d_]+",
        lambda m: (
            m[0] if _is_unit(m) else "A" if m[0].isupper() else "a" if m[0].islower() else "Aa"
        ),
        text,
    )
    return text[:24]


def _note_loss(name, lost, total, units=False, order=False):
    lost = [str(v) for v in lost]
    if lost:
        shapes = pd.Series([shape_of(v) for v in lost]).value_counts().index[:3]
        _loss[str(name)] = {"lost": len(lost), "of": int(total), "shapes": list(shapes)}
        if units:
            _loss[str(name)]["units"] = True
        if order:
            _loss[str(name)]["order"] = True
    else:
        _loss.pop(str(name), None)  # a later, better reading replaces an earlier one


def _note_ignored(name, unread, ignore, total):
    """What the program chose to leave out is reported too: `ignore` is a claim
    that values carry no information, and the claim can be wrong."""
    left_out = [str(v) for v in unread if shape_of(v) in ignore]
    if left_out:
        _ignored[str(name)] = {
            "left_out": len(left_out),
            "of": int(total),
            "shapes": sorted({shape_of(v) for v in left_out})[:3],
            "with_digits": sum(any(ch.isdigit() for ch in v) for v in left_out),
        }
    else:
        _ignored.pop(str(name), None)


def _key(value):
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return _re.sub(r"\s+", " ", str(value)).strip().casefold()


def is_missing(s):
    """True where a cell is empty or a usual stand-in for empty (N/A, -, null)."""
    return s.isna() | s.map(lambda v: isinstance(v, str) and v.strip().casefold() in _MISSING)


def files():
    return sorted(f for f in _os.listdir(_DIR) if f.lower().endswith((".csv", ".parquet")))


_PLAIN = _re.compile(r"-?(?:0|[1-9]\d*)(?:\.\d+)?(?:[eE][+-]?\d+)?")


def load(name=None):
    """One file as a DataFrame. Cells are trimmed and missing cells are NaN. A
    column is numeric only if every value is a plain number; anything else, such
    as ids with leading zeros or "1,200", stays text."""
    path = _os.path.join(_DIR, name) if name else _os.environ["CRUCIBLE_DATASET_PATH"]
    if path.lower().endswith(".parquet"):
        import polars as _pl

        frame = _pl.read_parquet(path)
        return pd.DataFrame({c: frame[c].to_list() for c in frame.columns})
    try:
        df = pd.read_csv(path, dtype=str, keep_default_na=False)
    except UnicodeDecodeError:
        df = pd.read_csv(path, dtype=str, keep_default_na=False, encoding="latin-1")
    df.columns = df.columns.str.strip()
    for c in df.columns:
        col = df[c].str.strip()
        col = col.mask(is_missing(col))
        known = col.dropna()
        if len(known) and known.map(lambda v: _PLAIN.fullmatch(v) is not None).all():
            col = _to_numeric(col)
        df[c] = col
    return df


_NUMBER = _re.compile(
    r"([+\-\u2212]?)\s*([^\W\d_]+\.?|[^\w\s.,+\-/()\u2212]+)?\s*([+\-\u2212]?)\s*"
    r"(\d[\d,]*(?:\.\d+)?|\.\d+)(?:[eE]([+-]?\d+))?\s*([^\W\d_]+|%)?"
)
_GROUPED = _re.compile(r"\d{1,3}(?:,\d{2,3})*,\d{3}(?:\.\d+)?")
_SCALES = {"k", "m", "mn", "mm", "b", "bn", "l", "lac", "lakh", "lakhs", "cr", "crore", "crores"}
_SCALES |= {"thousand", "million", "billion"}


def _parse_number(text, scales=False):
    """(value, unit) or None. Refuses anything with two readings, e.g. "1,5"."""
    text = text.strip()
    negative = text.startswith("(") and text.endswith(")")
    m = _NUMBER.fullmatch(text[1:-1].strip() if negative else text)
    if not m or (m[1] and m[3]):
        return None
    digits, suffix = m[4], (m[6] or "").casefold()
    if ("," in digits and not _GROUPED.fullmatch(digits)) or (suffix in _SCALES and not scales):
        return None
    value = float(digits.replace(",", "") + (f"e{m[5]}" if m[5] else ""))
    if negative or (m[1] or m[3]) not in ("", "+"):
        value = -value
    return value, ((m[2] or "").casefold(), suffix)


def number(s, units=None, ignore=()):
    """Text to numbers: "₹1,200.50", "1,234.5 kWh", "85%", "(300)". `units` maps
    each unit in a mixed column to a factor, with "" for no unit. A value it
    cannot read for certain becomes NaN and is reported. List a shape in
    `ignore` (as shown in the report) to accept losing it."""
    if pd.api.types.is_numeric_dtype(s):
        return s
    known = s[~is_missing(s)].astype(str)
    read = {v: _parse_number(v) for v in known.unique()}
    mixed = False
    if units is not None:
        factors = {_key(k): f for k, f in units.items()}
        for v in read:
            r = _parse_number(v, scales=True)
            factor = factors.get(r[1][1] or r[1][0]) if r else None
            read[v] = None if factor is None else (r[0] * factor, r[1])
    else:
        found = [{r[1][i] for r in read.values() if r and r[1][i]} for i in (0, 1)]
        mixed = any(len(u) > 1 for u in found)
    if mixed:  # two units: adding them up would be wrong
        read = {v: r if r and not any(r[1]) else None for v, r in read.items()}
    lost = [v for v in known if read[v] is None and shape_of(v) not in ignore]
    _note_loss(s.name, lost, len(known), units=mixed)
    _note_ignored(s.name, [v for v in known if read[v] is None], ignore, len(known))
    return s.map(lambda v: read[str(v)][0] if read.get(str(v)) else np.nan).astype(float)


_CLOCK = _re.compile(r"(\d+):([0-5]\d)(?::([0-5]\d))?")
_SPAN = _re.compile(r"(\d+(?:\.\d+)?)\s*([a-z]+)\.?")
_MINUTES = {"d": 1440, "day": 1440, "h": 60, "hr": 60, "hour": 60, "m": 1, "min": 1, "minute": 1}
_MINUTES |= {"s": 1 / 60, "sec": 1 / 60, "second": 1 / 60}


def duration(s, ignore=()):
    """Lengths of time to minutes: "1h 20m", "90 min", "2 hours", "01:20" (h:mm)."""

    def read(text):
        text = text.strip().casefold()
        clock = _CLOCK.fullmatch(text)
        if clock:
            return int(clock[1]) * 60 + int(clock[2]) + int(clock[3] or 0) / 60
        spans = _SPAN.findall(text)
        if not spans or _re.sub(r"[\s,]|and", "", _SPAN.sub("", text)):
            return None
        total = 0.0
        for amount, unit in spans:
            factor = _MINUTES.get(unit) or _MINUTES.get(unit.removesuffix("s"))
            if factor is None:
                return None
            total += float(amount) * factor
        return total

    known = s[~is_missing(s)].astype(str)
    done = {v: read(v) for v in known.unique()}
    lost = [v for v in known if done[v] is None and shape_of(v) not in ignore]
    _note_loss(s.name, lost, len(known))
    _note_ignored(s.name, [v for v in known if done[v] is None], ignore, len(known))
    return s.map(lambda v: np.nan if done.get(str(v)) is None else done[str(v)]).astype(float)


_SPLIT_DATE = _re.compile(r"(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{4})(?:[ T].*)?")


def date(s, day_first=None, ignore=()):
    """Text to dates, with mixed formats in one column. For 03/04/2024 the order
    is taken from other rows where it is certain; if none settles it, those
    values are reported as unread unless `day_first` is given."""
    if pd.api.types.is_datetime64_any_dtype(s):
        return s
    known = s[~is_missing(s)].astype(str)
    split = [m for m in map(_SPLIT_DATE.fullmatch, known.unique()) if m]
    if day_first is None and split:
        day = any(int(m[1]) > 12 for m in split)
        month = any(int(m[2]) > 12 for m in split)
        day_first = day if day != month else None

    def read(text):
        m = _SPLIT_DATE.fullmatch(text)
        try:
            if m:
                a, b, year = int(m[1]), int(m[2]), int(m[3])
                if a == b:
                    return pd.Timestamp(year, a, b)
                if day_first is None:
                    return pd.NaT
                return pd.Timestamp(year, b, a) if day_first else pd.Timestamp(year, a, b)
            if _re.fullmatch(r"\d+(\.\d+)?", text) and not _re.fullmatch(r"\d{8}", text):
                return pd.NaT  # a bare number is not certainly a date
            stamp = pd.Timestamp(text)
            return stamp.tz_localize(None) if stamp.tzinfo else stamp
        except (ValueError, OverflowError):
            return pd.NaT

    done = {v: read(v) for v in known.unique()}
    _note_loss(
        s.name,
        [v for v in known if done[v] is pd.NaT and shape_of(v) not in ignore],
        len(known),
        order=day_first is None and bool(split),
    )
    _note_ignored(s.name, [v for v in known if done[v] is pd.NaT], ignore, len(known))
    return _to_datetime(s.map(lambda v: done.get(str(v), pd.NaT)))


def tidy(s):
    """Labels that differ only in case or spaces become one spelling. Use before
    grouping, counting distinct labels or finding the top one."""
    known = s[~is_missing(s)]
    keys = known.map(_key)
    best = known.astype(str).str.strip().groupby(keys).agg(lambda g: g.value_counts().index[0])
    return s.map(lambda v: best.get(_key(v), np.nan))


def match(s, *texts):
    """True where a label equals any of `texts`, ignoring case and spaces."""
    wanted = {_key(t) for t in texts}
    hit = s.map(lambda v: not pd.isna(v) and _key(v) in wanted).astype(bool)
    if not hit.any():
        _facts["no_match"].append(str(s.name))
    return hit


_YES, _NO = {"yes", "y", "true", "t", "1"}, {"no", "n", "false", "f", "0"}


def yes_no(s):
    """Yes/Y/TRUE/1 and No/N/FALSE/0 as 1.0 and 0.0; missing stays NaN."""
    if s.dtype == bool:
        return s.astype(float)
    known = s[~is_missing(s)]
    _note_loss(s.name, [v for v in known if _key(v) not in _YES | _NO], len(known))
    return s.map(lambda v: 1.0 if _key(v) in _YES else 0.0 if _key(v) in _NO else np.nan)


def is_in(s, other):
    """True where a key also occurs in `other`, ignoring case and spaces."""
    keys = set(other.dropna().map(_key))
    return s.map(lambda v: not pd.isna(v) and _key(v) in keys).astype(bool)


def _numbers_of(keys):
    """{key: its number} if every key holds exactly one number and no two keys
    share it ("S-001" -> 1); otherwise None."""
    found = {k: _re.findall(r"\d+", k) for k in keys.dropna().unique()}
    if not found or any(len(n) != 1 for n in found.values()):
        return None
    numbers = {k: int(n[0]) for k, n in found.items()}
    return numbers if len(set(numbers.values())) == len(numbers) else None


def join(left, right, left_on, right_on, how="inner"):
    """Join on a key, ignoring case and spaces. Exact repeats in `right` are
    dropped first. Fails if the key still repeats on both sides, because every
    total after such a join is inflated."""
    right = right.drop_duplicates()
    a = left.assign(_k=left[left_on].map(_key))
    b = right.assign(_k=right[right_on].map(_key))
    a, b = a[left[left_on].notna()] if how == "inner" else a, b[right[right_on].notna()]
    if not set(a["_k"].dropna()) & set(b["_k"].dropna()):
        # "S-001" and "1": the same number written two ways, if nothing is ambiguous.
        x, y = _numbers_of(a["_k"]), _numbers_of(b["_k"])
        if x and y and 2 * len(set(x.values()) & set(y.values())) >= min(len(x), len(y)):
            a, b = a.assign(_k=a["_k"].map(x)), b.assign(_k=b["_k"].map(y))
            _facts["keys_by_number"] = [str(left_on), str(right_on)]
    if a["_k"].duplicated().any() and b["_k"].duplicated().any():
        raise ValueError("the join key repeats on both sides; reduce one side to one row per key")
    out = a.merge(b, on="_k", how=how, suffixes=("", "_right")).drop(columns="_k")
    if not len(out):
        looks = [
            ", ".join(sorted({shape_of(str(v)) for v in k.dropna()})[:3])
            for k in (a["_k"], b["_k"])
        ]
        raise ValueError(
            f"no key matched: left keys look like {looks[0]} and right keys like {looks[1]}; "
            "bring both to one form first"
        )
    _facts["joined_rows"] = len(out)
    return out


_to_numeric, _to_datetime = pd.to_numeric, pd.to_datetime


def _watch(convert):
    def watched(arg, *args, **kwargs):
        out = convert(arg, *args, **kwargs)
        if isinstance(arg, pd.Series) and isinstance(out, pd.Series):
            known = ~is_missing(arg)
            _note_loss(arg.name, arg[known & out.isna()].tolist(), int(known.sum()))
        return out

    return watched


pd.to_numeric, pd.to_datetime = _watch(_to_numeric), _watch(_to_datetime)


def _plain(v):
    if isinstance(v, dict):
        return {str(_plain(k)): _plain(x) for k, x in v.items()}
    if isinstance(v, pd.DataFrame):
        return [_plain(r) for r in v.to_dict("records")]
    if isinstance(v, (list, tuple, set, np.ndarray, pd.Series, pd.Index)):
        return [_plain(x) for x in v]
    if isinstance(v, (bool, np.bool_)):
        return bool(v)
    if isinstance(v, np.integer):
        return int(v)
    if isinstance(v, (float, np.floating)):
        return float(v) if np.isfinite(v) else None
    if v is None or v is pd.NaT or v is pd.NA:
        return None
    return v if isinstance(v, (int, str)) else str(v)


def _write(result):
    with open(_OUT, "w", encoding="utf-8") as fh:
        _json.dump(result, fh)
    raise SystemExit(0)


def answer(value, columns=()):
    """Give the final answer and stop. `columns` are the columns it came from."""
    loss = [{"column": c, **facts} for c, facts in _loss.items()]
    _write(
        {
            "value": _plain(value),
            "operation": "custom",
            "columns_used": [str(c) for c in columns],
            "data_loss": loss,
            "ignored": [{"column": c, **facts} for c, facts in _ignored.items()],
            **_facts,
        }
    )


def decline(reason):
    """Stop without an answer, because the data cannot give one."""
    loss = [{"column": c, **facts} for c, facts in _loss.items()]
    _write({"declined": str(reason)[:300], "operation": "custom", "data_loss": loss})


# ---------------------------------------------------------------- end of toolkit
