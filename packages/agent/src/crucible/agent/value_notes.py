"""Describe how a file's values are written, without quoting any of them.

A model that sees only "fee: String" cannot know the fees look like "₹4,131.06".
Sample rows would tell it, but put untrusted text into the prompt (threat T2).
These notes sit in between: digits become 9 and letters become A or a, so
"₹4,131.06" is shown as "₹9,999.9". Counts are aggregates over the column.

Well-known units next to a number stay ("9h 9m"). With `words=True` other single
words are left readable too ("absent"),
and columns whose few labels repeat list them, digits included ("Year 10").
Other numbers stay masked and long text is never shown, but labels are data, so
this is the caller's choice to make.
"""

from __future__ import annotations

import re
from collections import Counter

import polars as pl

_MISSING = frozenset({"", "-", "--", "?", "n/a", "na", "nan", "null", "none", "nil", "#n/a"})
_YES_NO = frozenset({"yes", "y", "true", "t", "1", "no", "n", "false", "f", "0"})
_MAX_SHAPES = 4
_MAX_LABELS = 12
_MAX_LABEL_CHARS = 24
_MAX_WORD_CHARS = 10
_SEPARATORS = re.compile(r"[,;|/]")
_MAX_SHAPE_CHARS = 24
_LEADING_ZERO = re.compile(r"0\d+")
_LETTERS = re.compile(r"[^\W\d_]+")
# Units of measurement are not data about anyone, and without them "39k" looks like
# a code. They stay readable, but only next to a number.
_UNITS = frozenset(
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
_CURRENCIES = frozenset(["usd", "eur", "gbp", "inr", "jpy", "rs"])


def _is_unit(m: re.Match[str]) -> bool:
    word = m[0].casefold()
    before = m.string[: m.start()].rstrip()[-1:]
    after = m.string[m.end() :].lstrip(" .")[:1]
    return (
        (word in _UNITS and before == "9")
        or (word in ("c", "f") and before == "°")
        or (word in _CURRENCIES and "9" in (before, after))
    )


def shape_of(text: str, *, words: bool = False) -> str:
    """Must match `shape_of` in toolkit.py, which reports losses the same way."""
    text = re.sub(r"\d{1,3}(?:,\d{2,3})+", "\0", text.strip())
    text = re.sub(r"\d{4}(?!\d)", "\1", text)
    text = re.sub(r"\d+", "9", text).replace("\0", "9,999").replace("\1", "9999")
    text = _LETTERS.sub(
        lambda m: (
            m[0]
            if (words and len(m[0]) <= _MAX_WORD_CHARS) or _is_unit(m)
            else "A"
            if m[0].isupper()
            else "a"
            if m[0].islower()
            else "Aa"
        ),
        text,
    )
    return text[:_MAX_SHAPE_CHARS]


def describe_text(values: pl.Series, *, words: bool = False) -> str:
    """Notes on one column read as text."""
    counts = Counter(v for v in values.to_list() if v is not None)
    total = len(values)
    if not total:
        return ""
    notes = []
    missing = sum(n for v, n in counts.items() if v.strip().casefold() in _MISSING)
    missing += values.null_count()
    if missing:
        notes.append(f"{missing} of {total} missing")
    known = Counter({v: n for v, n in counts.items() if v.strip().casefold() not in _MISSING})
    if not known:
        return "; ".join(notes)
    if any(_LEADING_ZERO.fullmatch(v.strip()) for v in known):
        notes.append("has leading zeros, so it is a code and not a quantity")
    size = sum(known.values())
    if all(v.strip().casefold() in _YES_NO for v in known):
        note = f"yes/no answers written {len(known)} ways"
        if len(known) > 2:
            note += ", such as words, single letters and 1/0: read them all, not one spelling"
        notes.append(note)
        return "; ".join(notes)
    # Shapes help with quantities and dates. For labels they only mislead.
    if sum(n for v, n in known.items() if any(ch.isdigit() for ch in v)) >= size / 2:
        shapes: Counter[str] = Counter()
        for v, n in known.items():
            shapes[shape_of(v, words=words)] += n
        shown = [f"`{s}` {100 * n / size:.0f}%" for s, n in shapes.most_common(_MAX_SHAPES)]
        if len(shapes) > _MAX_SHAPES:
            shown.append(f"{len(shapes) - _MAX_SHAPES} more forms")
        if len(shapes) > 1 or not re.fullmatch(
            r"-?9(9{3})?(\.9(9{3})?)?", shapes.most_common(1)[0][0]
        ):
            notes.append("written as " + ", ".join(shown))
    labels = Counter[str]()
    for v, n in known.items():
        labels[" ".join(v.split()).casefold()] += n
    items = {p.strip() for v in labels for p in _SEPARATORS.split(v)}
    listed = sum(n for v, n in labels.items() if _SEPARATORS.search(v))
    if (
        listed >= size / 4
        and len(items) <= max(_MAX_LABELS, len(labels) / 3)
        and not any(ch.isdigit() for i in items for ch in i)
    ):
        used = sorted({m for v in labels for m in _SEPARATORS.findall(v)})
        notes.append(
            f"a cell can hold a list, separated by {' or '.join(used)}, of {len(items)} different items"
        )
        labels = Counter(items)
    if (
        words
        and len(labels) <= min(_MAX_LABELS, size / 3)
        and all(len(v) <= _MAX_LABEL_CHARS for v in labels)
    ):
        notes.append("labels: " + ", ".join(f'"{v}"' for v, _ in labels.most_common()))
    notes.append(f"{len(labels)} distinct values")
    spelled = len({" ".join(v.split()).casefold() for v in known})
    if spelled < len(known) and len(labels) == spelled:
        notes.append(f"spelled {len(known)} ways, differing only in case or spaces")
    return "; ".join(notes)


def describe_extremes(values: pl.Series) -> str:
    """Point out numbers far outside the rest, such as a 999 used for "unknown"."""
    s = values.drop_nulls().cast(pl.Float64, strict=False).drop_nulls()
    if len(s) < 20:
        return ""
    q1, mid, q3 = (s.quantile(q) for q in (0.25, 0.5, 0.75))
    if q1 is None or mid is None or q3 is None or q3 == q1:
        return ""
    far = s.filter((s - mid).abs() > 10 * (q3 - q1))
    return f"{len(far)} values lie far outside the rest" if len(far) else ""


def find_total_row(numbers: dict[str, pl.Series]) -> bool:
    """True if the last row holds the sum of the rows above it in some column:
    a total printed into the data, which would double every sum."""
    for s in numbers.values():
        if len(s) < 4 or s[-1] is None or not s[-1]:
            continue
        above = s[:-1].drop_nulls()
        if len(above) >= 3 and abs(above.sum() - s[-1]) <= 1e-6 * max(1.0, abs(s[-1])):
            return True
    return False


def loose_numbers(values: pl.Series) -> pl.Series:
    """A rough numeric reading of text, for `find_total_row` only."""
    bare = values.str.strip_chars()
    digits = bare.str.replace_all(r"[^0-9.]", "").cast(pl.Float64, strict=False)
    negative = bare.str.starts_with("(") | bare.str.starts_with("-")
    return pl.select(pl.when(negative).then(-digits).otherwise(digits)).to_series()
