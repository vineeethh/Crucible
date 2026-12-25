"""Deterministic polars code generation from a validated plan.

Shared by the fake model (which uses it directly) and available as a reference
for the real-model path's few-shot prompt. Column names and filter values come
from untrusted uploaded data, so every embedded string uses `repr()` — a
hostile column name cannot break out of the generated source. (And even if it
could, the sandbox contains it: this is defense in depth, not the boundary.)

The generated program obeys the sandbox contract: read the dataset from
CRUCIBLE_DATASET_PATH, write a JSON object with a `value` field to
CRUCIBLE_RESULT_PATH. For grouped operations it also reports `ambiguous` when the
top two groups tie, so the verifier can route a genuinely unclear answer to
human review instead of picking arbitrarily.

A plan's filter is applied once, straight after the dataset is read, so every
operation sees only the matching rows.
"""

from __future__ import annotations

from textwrap import indent

from crucible.agent.schemas import AnalysisPlan, Filter, Operation

_HEADER = (
    "import json, os\n"
    "import polars as pl\n"
    "df = pl.read_csv(os.environ['CRUCIBLE_DATASET_PATH'], infer_schema_length=10000)\n"
)


def _emit(body: str) -> str:
    return (
        _HEADER + body + "\nwith open(os.environ['CRUCIBLE_RESULT_PATH'], 'w') as _fh:\n"
        "    json.dump(result, _fh, default=str)\n"
    )


# Over zero rows these still have a true answer (0). Every other operation has
# none, and must say so instead of reporting polars' empty sum of 0.
_ZERO_WHEN_EMPTY = frozenset(
    {Operation.COUNT, Operation.COUNT_DISTINCT, Operation.MISSING_COUNT, Operation.DEDUPE}
)

# The operator is the one plan string emitted as code rather than as a literal,
# so it is looked up here instead of being copied from the plan.
_COMPARISONS = {"==": "==", "!=": "!=", ">": ">", ">=": ">=", "<": "<", "<=": "<="}


def generate_source(plan: AnalysisPlan) -> str:
    body = _operation_body(plan)
    if body is None:
        # No supported template matched: emit a program that produces no value, so
        # verification abstains rather than the agent inventing an answer.
        return _emit("result = {'unsupported': True}\n")
    if plan.filter is None:
        return _emit(body)
    if plan.operation not in _ZERO_WHEN_EMPTY:
        empty = {
            "value": None,
            "operation": plan.operation.value,
            "columns_used": _columns_used(plan, _own_columns(plan)),
        }
        body = f"if df.height == 0:\n    result = {empty!r}\nelse:\n" + indent(body, "    ")
    return _emit(_filter_source(plan.filter) + body)


def _own_columns(plan: AnalysisPlan) -> list[str]:
    """The columns the operation itself reads, not counting the filter."""
    op = plan.operation
    col = plan.target_column
    group = plan.group_column
    if op in (Operation.COUNT, Operation.DEDUPE):
        return []
    if op in (
        Operation.MAX_BY_GROUP,
        Operation.MIN_BY_GROUP,
        Operation.GROUP_AGGREGATE,
        Operation.RANK_TOP_N,
    ):
        return [c for c in (group, col) if c]
    return [col] if col else []


def _columns_used(plan: AnalysisPlan, own: list[str]) -> list[str]:
    if plan.filter is None:
        return own
    return list(dict.fromkeys([*own, plan.filter.column]))


def _filter_source(f: Filter) -> str:
    """Source that narrows `df` to the matching rows. The column's type is only
    known when the program runs: numeric columns compare as numbers (and reject
    a value that is not a finite number), all others compare as exact text."""
    compare = _COMPARISONS[f.op]
    return (
        f"if df.schema[{f.column!r}].is_numeric():\n"
        "    try:\n"
        f"        wanted = int({f.value!r})\n"
        "    except ValueError:\n"
        f"        wanted = float({f.value!r})\n"
        "        if not abs(wanted) < float('inf'):\n"
        "            raise ValueError('filter value for a numeric column is not a finite number')\n"
        f"    df = df.filter(pl.col({f.column!r}) {compare} wanted)\n"
        "else:\n"
        f"    df = df.filter(pl.col({f.column!r}).cast(pl.Utf8) {compare} {f.value!r})\n"
    )


def _operation_body(plan: AnalysisPlan) -> str | None:
    """Source that computes `result` from `df`, or None if no template fits."""
    op = plan.operation
    col = plan.target_column
    group = plan.group_column
    used = _columns_used(plan, _own_columns(plan))

    if op is Operation.SUM and col:
        return (
            f"value = float(df[{col!r}].sum())\n"
            f"result = {{'value': value, 'operation': 'sum', 'columns_used': {used!r}}}\n"
        )
    if op is Operation.MEAN and col:
        # Matching rows can all be missing the target, leaving no mean to report.
        value = (
            f"float(df[{col!r}].mean())"
            if plan.filter is None
            else f"None if df[{col!r}].mean() is None else float(df[{col!r}].mean())"
        )
        return (
            f"value = {value}\n"
            f"result = {{'value': value, 'operation': 'mean', 'columns_used': {used!r}}}\n"
        )
    if op is Operation.COUNT_DISTINCT and col:
        return (
            f"value = int(df[{col!r}].n_unique())\n"
            f"result = {{'value': value, 'operation': 'count_distinct', 'columns_used': {used!r}}}\n"
        )
    if op is Operation.MISSING_COUNT and col:
        return (
            f"s = df[{col!r}]\n"
            "missing = int((s.is_null() | (s.cast(pl.Utf8, strict=False) == '')).sum())\n"
            f"result = {{'value': missing, 'operation': 'missing_count', 'columns_used': {used!r}}}\n"
        )
    if op is Operation.COUNT:
        return (
            "value = int(df.height)\n"
            f"result = {{'value': value, 'operation': 'count', 'columns_used': {used!r}}}\n"
        )
    if op in (Operation.MAX_BY_GROUP, Operation.MIN_BY_GROUP) and group:
        descending = "True" if op is Operation.MAX_BY_GROUP else "False"
        agg = f"pl.col({col!r}).sum()" if col else "pl.len()"
        return (
            "g = (\n"
            f"    df.group_by({group!r})\n"
            f"    .agg({agg}.alias('m'))\n"
            f"    .sort('m', descending={descending})\n"
            ")\n"
            "top = g.row(0)\n"
            "tie = g.height > 1 and g.row(1)[1] == top[1]\n"
            "result = {\n"
            "    'value': top[0],\n"
            "    'metric': float(top[1]),\n"
            "    'ambiguous': bool(tie),\n"
            f"    'operation': {op.value!r},\n"
            f"    'columns_used': {used!r},\n"
            "}\n"
        )

    if op is Operation.GROUP_AGGREGATE and group and col:
        reducer = plan.group_reducer
        if reducer == "count":
            agg_expr = "pl.len().alias('value')"
        else:
            # Rounded to 2dp: a stable, reviewable precision for a money-shaped
            # aggregate, and avoids exact-match golds depending on float summation
            # noise (the result_set_match oracle compares values exactly).
            agg_expr = f"pl.col({col!r}).{reducer}().round(2).alias('value')"
        return (
            "g = (\n"
            f"    df.group_by({group!r})\n"
            f"    .agg({agg_expr})\n"
            f"    .sort({group!r})\n"
            ")\n"
            "_table_path = os.path.join(os.path.dirname(os.environ['CRUCIBLE_RESULT_PATH']), 'table.csv')\n"
            "g.write_csv(_table_path)\n"
            "result = {\n"
            "    'value': g.to_dicts(),\n"
            "    'table_ref': 'table.csv',\n"
            "    'row_count': int(g.height),\n"
            f"    'columns': {[group, 'value']!r},\n"
            f"    'operation': {op.value!r},\n"
            f"    'columns_used': {used!r},\n"
            "}\n"
        )

    if op is Operation.DEDUPE:
        return (
            "duplicates = int(df.height - df.unique().height)\n"
            "result = {\n"
            "    'value': duplicates,\n"
            "    'operation': 'dedupe',\n"
            f"    'columns_used': {used!r},\n"
            "}\n"
        )

    if op is Operation.RANK_TOP_N and group and col and plan.top_n:
        reducer = plan.group_reducer
        agg_expr = (
            "pl.len().alias('value')"
            if reducer == "count"
            else f"pl.col({col!r}).{reducer}().round(2).alias('value')"
        )
        return (
            "g = (\n"
            f"    df.group_by({group!r})\n"
            f"    .agg({agg_expr})\n"
            "    .sort('value', descending=True)\n"
            f"    .head({int(plan.top_n)})\n"
            ")\n"
            "_table_path = os.path.join(os.path.dirname(os.environ['CRUCIBLE_RESULT_PATH']), 'table.csv')\n"
            "g.write_csv(_table_path)\n"
            "result = {\n"
            "    'value': g.to_dicts(),\n"
            "    'table_ref': 'table.csv',\n"
            "    'row_count': int(g.height),\n"
            f"    'columns': {[group, 'value']!r},\n"
            f"    'operation': {op.value!r},\n"
            f"    'columns_used': {used!r},\n"
            "}\n"
        )

    return None
