"""DS-1000, pandas subset (291 problems). https://github.com/xlang-ai/DS-1000

Each problem is a StackOverflow-style question with its own hidden test. The
test runs inside the sandbox next to the model's code, as upstream does.
"""

from __future__ import annotations

import gzip
import json
import re

from evals.benchmarks.harness import Task

INSTRUCTION = (
    "Write a short code following the given format and indentation. Place the "
    "executable code between <code> and </code> tags, without any other "
    "non-executable things.\n\n"
)

# A failed assertion means "wrong answer"; any other exception is a crash. A
# crash is reported with the line of the solution, not of this wrapper.
_WRAPPER = """
import json, os, sys, traceback, warnings
warnings.filterwarnings("ignore")
context = {context!r}
solution = {solution!r}
space = {{}}
exec(compile(context, "<test>", "exec"), space)  # so "<string>" is only ever the solution
try:
    space["test_execution"](solution)
    if "test_string" in space:
        space["test_string"](solution)
    passed = True
except AssertionError:
    passed = False
except BaseException as exc:
    skip = space["exec_context"].split("[insert]")[0].count("\\n")
    frames = [f.lineno for f in traceback.extract_tb(exc.__traceback__) if f.filename == "<string>"]
    line = getattr(exc, "lineno", None) or (frames[-1] if frames else 0)
    print('Traceback:\\n  File "program.py", line %d' % (line - skip), file=sys.stderr)
    print("%s: %s" % (type(exc).__name__, exc), file=sys.stderr)
    sys.exit(1)
with open(os.environ["CRUCIBLE_RESULT_PATH"], "w") as f:
    json.dump({{"passed": passed}}, f)
"""


def load(library: str = "Pandas") -> list[Task]:
    from evals.benchmarks.download import DATA

    tasks = []
    with gzip.open(DATA / "ds1000" / "data" / "ds1000.jsonl.gz", "rt", encoding="utf-8") as fh:
        for line in fh:
            row = json.loads(line)
            meta = row["metadata"]
            if meta["library"] != library:
                continue
            tasks.append(
                Task(
                    id=f"ds1000-{meta['problem_id']}",
                    prompt=INSTRUCTION + row["prompt"],
                    wrap=lambda code, context=row["code_context"]: _WRAPPER.format(
                        context=context, solution=code
                    ),
                    grade=lambda result: result.get("passed") is True,
                    # Names in the prompt are not secret from the model.
                    columns=tuple(set(re.findall(r"['\"]([^'\"\n]+)['\"]", row["prompt"]))),
                    tags=(meta["perturbation_type"],),
                    reference=row["reference_code"],
                )
            )
    return tasks
