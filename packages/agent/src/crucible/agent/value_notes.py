"""Describe how a file's values are written, without quoting any of them.

A model that sees only "fee: String" cannot know the fees look like "₹4,131.06".
Sample rows would tell it, but put untrusted text into the prompt (threat T2).
These notes sit in between: digits become 9 and letters become A or a, so
"₹4,131.06" is shown as "₹9,999.9". Counts are aggregates over the column.
"""

from __future__ import annotations

import re
from collections import Counter

import polars as pl

_MISSING = frozenset({"", "-", "--", "?", "n/a", "na", "nan", "null", "none", "nil", "#n/a"})
_YES_NO = frozenset({"yes", "y", "true", "t", "1", "no", "n", "false", "f", "0"})
_MAX_SHAPES = 4
_MAX_SHAPE_CHARS = 24
_LEADING_ZERO = re.compile(r"0\d+")
_LETTERS = re.compile(r"[^\W\d_]+")


def shape_of(text: str) -> str:
    """Must match `shape_of` in toolkit.py, which reports losses the same way."""
    text = re.sub(r"\d{1,3}(?:,\d{2,3})+", "\0", text.strip())
    text = re.sub(r"\d{4}(?!\d)", "\1", text)
    text = re.sub(r"\d+", "9", text).replace("\0", "9,999").replace("\1", "9999")
    text = _LETTERS.sub(lambda m: "A" if m[0].isupper() else "a" if m[0].islower() else "Aa", text)
    return text[:_MAX_SHAPE_CHARS]


def describe_text(values: pl.Series) -> str:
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
        notes.append(f"yes/no answers written {len(known)} ways")
        return "; ".join(notes)
    # Shapes help with quantities and dates. For labels they only mislead.
    if sum(n for v, n in known.items() if any(ch.isdigit() for ch in v)) >= size / 2:
        shapes: Counter[str] = Counter()
        for v, n in known.items():
            shapes[shape_of(v)] += n
        shown = [f"`{s}` {100 * n / size:.0f}%" for s, n in shapes.most_common(_MAX_SHAPES)]
        if len(shapes) > _MAX_SHAPES:
            shown.append(f"{len(shapes) - _MAX_SHAPES} more forms")
        if len(shapes) > 1 or not re.fullmatch(
            r"-?9(9{3})?(\.9(9{3})?)?", shapes.most_common(1)[0][0]
        ):
            notes.append("written as " + ", ".join(shown))
    labels = {" ".join(v.split()).casefold() for v in known}
    notes.append(f"{len(labels)} distinct values")
    if len(labels) < len(known):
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
