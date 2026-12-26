"""Rewrite CSV files saved with European settings into the usual form.

Where the comma is the decimal sign, spreadsheets separate fields with ";" and
write 6.244,13 for six thousand. Everything downstream (the upload profile, the
manifest, the sandboxed program) reads comma-separated files with decimal
points, so such a file is rewritten once, before any of them sees it. A file
that already reads as comma-separated is returned byte for byte.

Knows how numbers are written, never what a column means.
"""

from __future__ import annotations

import csv
import io
import re
from collections.abc import Sequence

_SAMPLE_CHARS = 100_000
_OTHER_SEPARATORS = (";", "\t", "|")

_SPACE = " \u00a0\u202f'"
# An amount with at most a short unit or currency around it, never other digits.
_AMOUNT = re.compile(r"([^\d,.]{0,8})(\d[\d.," + _SPACE + r"]*\d|\d)([^\d,.]{0,8})")
_COMMA_DECIMAL = re.compile(
    r"(?:\d+|[1-9]\d{0,2}(?:\.\d{3})+|[1-9]\d{0,2}(?:[" + _SPACE + r"]\d{3})+)(?:,\d+)?"
)
_POINT_DECIMAL = re.compile(r"(?:\d+|[1-9]\d{0,2}(?:,\d{3})+)(?:\.\d+)?")


def _records(text: str, separator: str) -> list[list[str]]:
    return [r for r in csv.reader(io.StringIO(text, newline=""), delimiter=separator) if r]


def _separator(text: str) -> str:
    """The separator that gives every row as many fields as the header. The
    comma wins if it does, and also if nothing does."""
    sample = text[:_SAMPLE_CHARS]
    for separator in (",", *_OTHER_SEPARATORS):
        try:
            rows = _records(sample, separator)
        except csv.Error:
            continue
        if len(sample) < len(text):
            rows = rows[:-1]  # cut off in the middle
        if rows and len(rows[0]) > 1 and all(len(r) == len(rows[0]) for r in rows):
            return separator
    return ","


def _style(number: str) -> str | None:
    """Either "comma" or "point" for a number that reads only one way, "either" for one
    like 1.234 or 1,234, "neither" for a date or version, None for a whole number."""
    comma = _COMMA_DECIMAL.fullmatch(number) is not None
    point = _POINT_DECIMAL.fullmatch(number) is not None
    if "," not in number and "." not in number and (comma or point):
        return None
    if comma and point:
        return "either"
    return "comma" if comma else "point" if point else "neither"


def _to_point(number: str) -> str:
    return re.sub(r"[." + _SPACE + "]", "", number).replace(",", ".")


def _decode(data: bytes) -> str:
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16", errors="replace")
    for encoding in ("utf-8-sig", "cp1252"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("latin-1")


def _comma_columns(rows: Sequence[Sequence[str]], width: int) -> tuple[set[int], set[int]]:
    """Columns whose numbers use a decimal comma, and those that read two ways.
    A column of numbers like 1.234 follows the other columns of its file."""
    commas, points, unsure = set[int](), set[int](), set[int]()
    for i in range(width):
        cells = [r[i].strip() for r in rows if r[i].strip()]
        amounts = [m[2] for m in map(_AMOUNT.fullmatch, cells) if m]
        if not cells or 2 * len(amounts) < len(cells):
            continue  # text that happens to hold a number here and there
        styles = {_style(a) for a in amounts}
        if "neither" in styles or {"comma", "point"} <= styles:
            continue  # dates, versions, or two conventions in one column
        if "comma" in styles:
            commas.add(i)
        elif "point" in styles:
            points.add(i)
        elif "either" in styles:
            unsure.add(i)
    if commas and not points:
        return commas | unsure, set()
    return commas, unsure


def standard_csv(data: bytes) -> tuple[bytes, str | None]:
    """`(data, note)`. The note says in plain words what was assumed about the
    file, for whoever reads the answer; None means the bytes are unchanged."""
    text = _decode(data)
    if "\n" not in text:
        text = text.replace("\r", "\n")
    separator = _separator(text)
    if separator == ",":
        return data, None
    try:
        header, *rows = _records(text, separator)
    except csv.Error:
        return data, None
    if any(len(r) != len(header) for r in rows):
        return data, None  # past the sample the rows do not line up: do not guess
    commas, unsure = _comma_columns(rows, len(header))
    for row in rows:
        for i in commas:
            m = _AMOUNT.fullmatch(row[i].strip())
            if m:
                row[i] = m[1] + _to_point(m[2]) + m[3]
    out = io.StringIO()
    csv.writer(out, lineterminator="\n").writerows([header, *rows])

    note = f"fields are separated by {'a tab' if separator == chr(9) else repr(separator)}"
    if commas:
        names = ", ".join(repr(header[i].strip()) for i in sorted(commas))
        note += f"; numbers in {names} were read with a decimal comma (1.234,5 is 1234.5)"
    if unsure:
        names = ", ".join(repr(header[i].strip()) for i in sorted(unsure))
        note += (
            f"; numbers in {names} can be read two ways, and were read with a decimal point "
            "(1.234 is a little over one)"
        )
    return out.getvalue().encode("utf-8"), note
