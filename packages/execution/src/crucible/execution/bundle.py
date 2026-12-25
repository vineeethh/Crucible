"""Read a host directory of CSV/Parquet files into sandbox inputs.

Generic by design: it knows file extensions and nothing else. How the files
relate to each other is for the analysis to work out, never for the platform.
"""

from __future__ import annotations

import hashlib
from collections.abc import Sequence
from pathlib import Path

from crucible.execution.protocol import DatasetInput, validate_bundle

DATA_MEDIA_TYPES: dict[str, str] = {
    ".csv": "text/csv",
    ".parquet": "application/vnd.apache.parquet",
}


def load_bundle(dataset_dir: str | Path) -> tuple[DatasetInput, ...]:
    """Every top-level CSV/Parquet file in `dataset_dir`, sorted by name.
    Symlinks are skipped so a bundle cannot reach outside its own directory."""
    root = Path(dataset_dir)
    if not root.is_dir():
        raise ValueError(f"not a directory: {root}")
    files = []
    for entry in sorted(root.iterdir()):
        media_type = DATA_MEDIA_TYPES.get(entry.suffix.lower())
        if media_type is None or entry.is_symlink() or not entry.is_file():
            continue
        content = entry.read_bytes()
        files.append(
            DatasetInput(
                filename=entry.name,
                media_type=media_type,
                sha256=hashlib.sha256(content).hexdigest(),
                content=content,
            )
        )
    if not files:
        raise ValueError(f"no CSV or Parquet files in {root}")
    validate_bundle(files)
    return tuple(files)


def bundle_sha256(files: Sequence[DatasetInput]) -> str:
    """Content identity of a bundle: the file's own hash when there is one file,
    otherwise a hash over every (name, hash) pair, independent of order."""
    if len(files) == 1:
        return files[0].sha256
    lines = sorted(f"{f.safe_name}\x1f{f.sha256}" for f in files)
    return hashlib.sha256("\x1e".join(lines).encode("utf-8")).hexdigest()
