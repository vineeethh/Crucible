"""Turn a crashed program's stderr into a message that is safe to show a model.

A repair needs the exception and the line that raised it. But exception text
often quotes the cell that caused it, and cell values are untrusted text that
must stay out of prompts (threat T2). So anything quoted is replaced unless the
model already knows it, and so is any longer phrase that occurs in the data.
This is best effort: it narrows the channel, it does not prove it closed.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence

_FRAME = re.compile(r'File "[^"]*program\.py", line (\d+)')
_EXCEPTION = re.compile(r"^[A-Za-z_][\w.]*(?:Error|Exception|Warning|Interrupt|Exit)\b")
_QUOTED = re.compile(r"`+([^`]*)`+|'([^']*)'|\"([^\"]*)\"")
_DTYPE = re.compile(
    r"(?:[iu]\d+|f\d+|str|bool|u?int\d*|float\d*|string|object|date|time|datetime\S*|null|cat)",
    re.I,
)
_HIDDEN = "<value>"
_MAX_CHARS = 600
_MIN_PHRASE = 4


def describe_error(
    stderr: str,
    *,
    source: str,
    columns: Iterable[str],
    contents: Sequence[bytes] = (),
    skip_lines: int = 0,
) -> str:
    """The exception, the failing source line, and nothing from the data.
    Empty if stderr holds no traceback. `skip_lines` is the number of platform
    lines in front of `source` in the program that ran."""
    lines = stderr.strip().splitlines()
    start = next((i for i in range(len(lines) - 1, -1, -1) if _EXCEPTION.match(lines[i])), None)
    if start is None:
        return ""
    known = set(columns)
    message = " ".join(line.strip() for line in lines[start : start + 4])

    def hide_quoted(m: re.Match[str]) -> str:
        text = next(g for g in m.groups() if g is not None)
        keep = text in known or _DTYPE.fullmatch(text) or (text and text in source)
        return m.group(0) if keep else _HIDDEN

    message = _QUOTED.sub(hide_quoted, message)
    # Unquoted values, e.g. "unable to parse: 12th of Never, at position 0".
    name, sep, rest = message.partition(":")
    parts = re.split(r"([:,;]\s+)", rest)
    message = name + sep + "".join(_hide_phrase(p, source, known, contents) for p in parts)

    found = [int(n) - skip_lines for n in _FRAME.findall("\n".join(lines[:start]))]
    frames = [n for n in found if n > 0]  # the model's own lines, not the platform's
    where = ""
    source_lines = source.splitlines()
    if frames and frames[-1] <= len(source_lines):
        n = frames[-1]
        where = f"\nat line {n}: {source_lines[n - 1].strip()[:200]}"
    return message[:_MAX_CHARS] + where


def _hide_phrase(part: str, source: str, known: set[str], contents: Sequence[bytes]) -> str:
    text = part.strip()
    if len(text) < _MIN_PHRASE or text in known or text in source:
        return part
    needle = text.encode("utf-8")
    return part.replace(text, _HIDDEN) if any(needle in c for c in contents) else part
