"""The prompt for questions over data files. It shows what the product shows a
model: file names, column names, types and null ratios, but no cell values."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import replace

import polars as pl

from crucible.agent import build_manifest, free_form, prompts
from crucible.agent.csv_text import name_columns_like_pandas
from crucible.agent.state import ColumnView
from crucible.domain import standard_csv
from crucible.execution import DatasetInput

INSTRUCTION = """Write one Python program that answers a question about data files.

- The files are in the read-only directory named by the CRUCIBLE_DATASET_DIR environment variable.
- pandas 1.5.3, numpy, scipy and scikit-learn are installed. There is no network.
- Real files are messy. Check the values and clean what the question needs before computing.
- Write the answer as one JSON object to the path in the CRUCIBLE_RESULT_PATH environment variable. \
Convert numpy values to plain Python first.
- If the files cannot answer the question, or it could mean more than one column, do not guess: \
write {"abstain": "<reason>"} instead.
- Reply with the program only, in one ```python block."""


def _file_form(files: Sequence[DatasetInput]) -> str:
    """The agent's files are rewritten to plain CSV for it. One prompt gets the
    raw file, so it is told what the agent's reader found out."""
    return "".join(
        f"\n\nIn the raw file {f.safe_name}, {note}."
        for f in files
        if (note := standard_csv(f.content or b"")[1])
    )


def describe_files(files: Sequence[DatasetInput]) -> tuple[str, tuple[str, ...]]:
    try:
        columns = [c for f in build_manifest(files) for c in f.columns]
        return prompts._schema_block(columns) + _file_form(files), tuple(c.name for c in columns)
    except ValueError:
        # Not UTF-8, or rows of uneven length: still name the columns.
        views: list[ColumnView] = []
        for f in files:
            frame = pl.read_csv(
                f.content or b"",
                encoding="latin-1",
                infer_schema=False,
                truncate_ragged_lines=True,
            )
            views += [
                ColumnView(
                    name=c,
                    dtype="unknown (the file does not parse cleanly as UTF-8 CSV)",
                    file=f.safe_name,
                    file_row_count=frame.height,
                    null_ratio=frame[c].null_count() / max(frame.height, 1),
                )
                for c in frame.columns
            ]
        return prompts._schema_block(views), tuple(v.name for v in views)


def program_prompt(
    question: str, contract: str, files: Sequence[DatasetInput]
) -> tuple[str, tuple[str, ...]]:
    schema, columns = describe_files(files)
    return f"{INSTRUCTION}\n\n{schema}\n\nQuestion: {question}\n\n{contract}", columns


def show_data(prompt: str, files: Sequence[DatasetInput], show: str) -> str:
    """The same prompt with the file description a free-form agent gets at this
    `--show` level. Without it, comparing the two would also compare how much of
    the data each one sees."""
    plain, _ = describe_files(files)
    assert plain in prompt
    try:
        columns = [
            c
            for f in build_manifest(
                [replace(f, content=name_columns_like_pandas(f.content or b"")) for f in files],
                words=show != "masked",
                sample_rows=5 if show == "samples" else 0,
            )
            for c in f.columns
        ]
    except ValueError:
        return prompt
    # load() is a helper that only the agent has.
    text = re.sub(r', opened with load\("[^"]*"\)', "", free_form.describe_files(columns))
    legend = (
        "In a format such as `₹9,999.9`, 9 stands for digits; A, a and Aa stand for hidden words, "
        "and any other word is shown as it is. The notes were computed from the whole file."
    )
    return prompt.replace(plain, f"{legend}\n\n{text}{_file_form(files)}")
