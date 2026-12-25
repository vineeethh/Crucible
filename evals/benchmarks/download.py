"""Fetch the third-party benchmarks into evals/benchmarks/data/ (not in git).

    uv run python -m evals.benchmarks.download            # both
    uv run python -m evals.benchmarks.download ds1000

Every file comes from a fixed upstream revision and must match the SHA-256 in
sources.json, so two people always run the same questions.
"""

from __future__ import annotations

import hashlib
import json
import sys
import urllib.parse
from pathlib import Path

import httpx

HERE = Path(__file__).resolve().parent
DATA = HERE / "data"


def fetch(name: str) -> None:
    source = json.loads((HERE / "sources.json").read_text())[name]
    root = DATA / name
    for rel, expected in source["files"].items():
        target = root / rel
        if target.is_file() and _sha(target.read_bytes()) == expected:
            continue
        url = f"{source['base_url']}/{urllib.parse.quote(rel)}"
        response = httpx.get(url, timeout=60, follow_redirects=True)
        response.raise_for_status()
        content = response.content
        if _sha(content) != expected:
            raise SystemExit(f"{name}/{rel}: hash mismatch, refusing to use it")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
    print(f"{name}: {len(source['files'])} files verified ({source['license']})")


def _sha(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


if __name__ == "__main__":
    for benchmark in sys.argv[1:] or ("ds1000", "dabench"):
        fetch(benchmark)
