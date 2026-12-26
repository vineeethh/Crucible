"""A generic manifest of a dataset bundle.

For every file: name, row count, column names, dtypes, null ratios and, only
when asked for, a few sample rows. It records what is in each file and stops
there. It never guesses keys, join paths or what a column means: a wrong guess
here would be handed to the model as if it were a fact.

Runs on the host with no model involved. Sample rows are raw cell values, which
are untrusted text, so they are off unless the caller asks (threat T2).
"""

from __future__ import annotations

import io
from collections.abc import Sequence

import polars as pl

from crucible.agent.csv_text import normalise_csv
from crucible.agent.state import ColumnView, FileManifest
from crucible.agent.value_notes import (
    describe_extremes,
    describe_text,
    find_total_row,
    loose_numbers,
)
from crucible.execution import DatasetInput

_PARQUET = "application/vnd.apache.parquet"
MAX_SAMPLE_ROWS = 5
_MAX_SAMPLE_CHARS = 80


def read_frame(data: bytes, media_type: str) -> pl.DataFrame:
    """Parse one file the way a plain `pl.read_csv` in the sandbox would, so the
    dtypes reported are the ones the program will meet. Raises on failure."""
    if media_type == _PARQUET:
        return pl.read_parquet(io.BytesIO(data))
    return pl.read_csv(io.BytesIO(normalise_csv(data)), infer_schema_length=10_000)


def _notes(f: DatasetInput, frame: pl.DataFrame, words: bool) -> tuple[dict[str, str], str]:
    """Masked notes per column, and one about the file."""
    text = frame
    if f.media_type != _PARQUET:
        text = pl.read_csv(io.BytesIO(normalise_csv(f.content or b"")), infer_schema=False)
    notes = {}
    for name in frame.columns:
        parts = [describe_text(text[name], words=words)] if text[name].dtype == pl.String else []
        if frame[name].dtype.is_numeric():
            parts.append(describe_extremes(frame[name]))
        notes[name] = "; ".join(filter(None, parts))
    file_note = f"{frame.height} rows"
    try:
        repeats = text.height - text.unique().height
    except pl.exceptions.PolarsError:  # e.g. nested Parquet columns
        repeats = 0
    if repeats:
        file_note += f", {repeats} of them exact repeats of another row"
    numbers = {
        c: loose_numbers(text[c]) if text[c].dtype == pl.String else text[c].cast(pl.Float64)
        for c in text.columns
        if text[c].dtype == pl.String or text[c].dtype.is_numeric()
    }
    if find_total_row(numbers):
        file_note += (
            "; the last row is a total of the rows above it, not a record: remove it by a "
            "condition on its label or blank cells, never by position"
        )
    return notes, file_note


def _column(frame: pl.DataFrame, name: str, file: str, sample_rows: int) -> ColumnView:
    series = frame[name]
    nulls = series.null_count()
    low = high = None
    distinct: int | None = None
    if series.dtype.is_numeric():
        lo, hi = series.min(), series.max()
        low = None if lo is None else str(lo)
        high = None if hi is None else str(hi)
    try:
        distinct = series.drop_nulls().n_unique()
    except pl.exceptions.PolarsError:  # e.g. nested Parquet columns
        distinct = None
    return ColumnView(
        name=name,
        dtype=str(series.dtype),
        distinct_count=distinct,
        null_count=nulls,
        min_value=low,
        max_value=high,
        file=file,
        file_row_count=frame.height,
        null_ratio=round(nulls / frame.height, 4) if frame.height else 0.0,
        samples=["" if v is None else str(v)[:_MAX_SAMPLE_CHARS] for v in series.head(sample_rows)]
        if sample_rows
        else [],
    )


def build_manifest(
    files: Sequence[DatasetInput], *, sample_rows: int = 0, words: bool = False
) -> list[FileManifest]:
    """One entry per file, in the order given. Raises ValueError, naming the
    file, if any file cannot be read: analysing part of a bundle would give an
    answer that silently ignores data."""
    sample_rows = max(0, min(sample_rows, MAX_SAMPLE_ROWS))
    manifest = []
    for f in files:
        if f.content is None:
            raise ValueError(f"{f.safe_name}: no content to profile")
        try:
            frame = read_frame(f.content, f.media_type)
        except Exception as exc:
            raise ValueError(f"{f.safe_name}: could not be read ({type(exc).__name__})") from exc
        notes, file_note = _notes(f, frame, words)
        manifest.append(
            FileManifest(
                file=f.safe_name,
                row_count=frame.height,
                columns=[
                    _column(frame, c, f.safe_name, sample_rows).model_copy(
                        update={"note": notes[c], "file_note": file_note}
                    )
                    for c in frame.columns
                ],
            )
        )
    return manifest
