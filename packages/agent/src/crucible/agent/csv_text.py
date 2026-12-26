"""CSV bytes in the one form polars reads: UTF-8 with `\\n` line ends.

pandas, which generated programs load with, accepts files that end lines with a
bare carriage return or use Latin-1. polars reads the first as a single header
line with no rows and refuses the second, so the profile would describe a
different table from the one the program sees.
"""

from __future__ import annotations

import csv
import io

from crucible.domain import standard_csv


def normalise_csv(data: bytes) -> bytes:
    data, _ = standard_csv(data)
    if b"\r" in data and b"\n" not in data:
        data = data.replace(b"\r", b"\n")
    try:
        data.decode("utf-8")
    except UnicodeDecodeError:
        data = data.decode("latin-1").encode("utf-8")
    return data


def name_columns_like_pandas(data: bytes) -> bytes:
    """Write out the names pandas gives to blank and repeated headers ("Unnamed: 8",
    "score.1"). polars picks other names, so a profile, or a copy of the file
    with its columns moved, would not match what a pandas program looks up."""
    text = normalise_csv(data).decode("utf-8-sig")
    lines = io.StringIO(text, newline="")
    try:
        header = next(csv.reader(lines))
    except (StopIteration, csv.Error):
        return data
    names = [h if h else f"Unnamed: {i}" for i, h in enumerate(header)]
    taken, out, count = set(names), [], dict[str, int]()
    for name in names:
        new = name
        while name in count and new in taken:
            new = f"{name}.{count[name]}"
            count[name] += 1
        count.setdefault(name, 1)
        taken.add(new)
        out.append(new)
    if out == header:
        return data
    first = io.StringIO()
    csv.writer(first, lineterminator="\n").writerow(out)
    return (first.getvalue() + lines.read()).encode("utf-8")
