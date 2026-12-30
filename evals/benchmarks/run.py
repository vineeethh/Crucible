"""Run a benchmark.

    # check the harness itself with known-good solutions (no model needed)
    uv run python -m evals.benchmarks.run ds1000 --reference

    # a local model through Ollama
    uv run python -m evals.benchmarks.run messy --model qwen3.5:4b --reasoning-effort none

    # the OpenRouter model named in .env
    uv run python -m evals.benchmarks.run messy --openrouter

    # any other hosted model: the key is read from OPENAI_API_KEY, never from a flag
    uv run python -m evals.benchmarks.run dabench --base-url https://... --model ...

Results are appended one question at a time, so an interrupted run resumes.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import random
import re
import sys
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace

from dotenv import dotenv_values
from evals.benchmarks.harness import (
    ABSTAIN,
    REPO,
    ChatModel,
    Record,
    ReferenceModel,
    Task,
    judge,
    make_executor,
    render,
    solve,
    summarize,
    thinks,
)

from crucible.agent.policy import MAX_REVISIONS

BENCHMARKS = ("ds1000", "dabench", "messy", "messy-clean", "holdout", "holdout2")


def load(name: str) -> list[Task]:
    if name == "ds1000":
        from evals.benchmarks import ds1000

        return ds1000.load()
    if name == "dabench":
        from evals.benchmarks import dabench

        return dabench.load()
    if name == "holdout":
        from evals.benchmarks import holdout

        return holdout.load()
    if name == "holdout2":
        from evals.benchmarks import holdout2

        return holdout2.load()
    from evals.benchmarks import messy

    return messy.load("clean" if name == "messy-clean" else "dirty")


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="evals.benchmarks.run")
    p.add_argument("benchmark", choices=BENCHMARKS)
    p.add_argument("--model")
    p.add_argument(
        "--openrouter",
        action="store_true",
        help="use OPENROUTER_* from .env; --model picks a different OpenRouter model",
    )
    p.add_argument("--base-url", default="http://localhost:11434/v1")
    p.add_argument("--reasoning-effort", help="e.g. 'none' to switch a local model's thinking off")
    p.add_argument(
        "--agent",
        choices=("menu", "free"),
        help="run the real Crucible agent instead of one prompt, with its fixed menu "
        "of operations or with free-form plans",
    )
    p.add_argument(
        "--show",
        choices=("masked", "words", "samples"),
        help="what the model sees of the data: formats with all content masked, formats with single "
        "words readable, or that plus five sample rows. Default: masked for a free-form agent, "
        "and only names and types for one prompt",
    )
    p.add_argument(
        "--twice",
        action="store_true",
        help="let the free-form agent solve each question twice and compare the answers",
    )
    p.add_argument(
        "--reflect",
        action="store_true",
        help="a reflective LLM without Crucible: one prompt, then the model reviews its own "
        "answer up to twice. Use with --reasoning-effort; sees masked data unless --show is given",
    )
    p.add_argument("--reference", action="store_true", help="use the known-good solutions")
    p.add_argument("--limit", type=int, help="a random but fixed sample of this many questions")
    p.add_argument("--workers", type=int, default=1)
    p.add_argument("--fresh", action="store_true", help="discard earlier results")
    p.add_argument(
        "--regrade", action="store_true", help="grade the saved answers again; runs nothing new"
    )
    args = p.parse_args(argv)
    api_key = os.environ.get("OPENAI_API_KEY")
    if args.openrouter:
        env = {**dotenv_values(REPO / ".env"), **os.environ}
        api_key = env.get("OPENROUTER_API_KEY")
        args.base_url = "https://openrouter.ai/api/v1"
        args.model = args.model or env.get("OPENROUTER_MODEL")
        if not (api_key and args.model):
            p.error("set OPENROUTER_API_KEY and OPENROUTER_MODEL in .env first")
        if (env.get("OPENROUTER_REASONING") or "").lower() in ("false", "0", "no"):
            args.reasoning_effort = args.reasoning_effort or "none"
    if bool(args.model) == args.reference:
        p.error("give either --model or --reference")
    if args.show and (args.reference or args.benchmark == "ds1000"):
        p.error("--show needs --model and a benchmark with data files")
    if args.twice and args.agent != "free":
        p.error("--twice needs --agent free")
    if args.agent and (args.reference or args.benchmark == "ds1000"):
        p.error("--agent needs --model and a benchmark with data files")
    if args.reflect:
        if args.agent or args.reference or args.benchmark == "ds1000":
            p.error("--reflect needs --model, a benchmark with data files, and no --agent")
        args.show = args.show or "masked"  # what the free-form agent sees

    tasks = load(args.benchmark)
    if args.reference:
        tasks = [t for t in tasks if t.reference is not None]
        if not tasks:
            p.error(f"{args.benchmark} publishes no reference solutions")
    if args.limit and args.limit < len(tasks):
        tasks = random.Random(0).sample(tasks, args.limit)

    if args.show and not args.agent:
        from evals.benchmarks.prompt import show_data

        tasks = [replace(t, prompt=show_data(t.prompt, t.files, args.show)) for t in tasks]

    model: ChatModel | ReferenceModel
    if args.reference:
        model = ReferenceModel({t.prompt: t.reference or "" for t in tasks})
    else:
        model = ChatModel(
            args.base_url,
            args.model,
            api_key,
            reasoning_effort=args.reasoning_effort,
        )

    out = REPO / "evals" / "reports" / "benchmarks"
    out.mkdir(parents=True, exist_ok=True)
    stem = f"{args.benchmark}-{re.sub(r'[^A-Za-z0-9.]+', '-', model.name)}"
    if args.agent:
        stem += "-agent" if args.agent == "menu" else f"-agent-free-{args.show or 'masked'}"
        stem += "-twice" if args.twice else ""
    elif args.show:
        stem += f"-one-prompt-{args.show}"
        stem += "-reflect" if args.reflect else ""
    if thinks(args.reasoning_effort):
        stem += f"-reasoning-{args.reasoning_effort}"
    log = out / f"{stem}.jsonl"
    if args.fresh:
        log.unlink(missing_ok=True)
    done: dict[str, Record] = {}
    if log.exists():
        for line in log.read_text(encoding="utf-8").splitlines():
            r = Record(**json.loads(line))
            if r.outcome != "model_error":  # worth another try
                done[r.id] = r

    if args.regrade:
        tasks = [t for t in tasks if t.id in done]
        for t in tasks:
            r = done[t.id]
            if not isinstance(r.result, dict):
                continue
            verdict = t.grade(r.result)
            if verdict == ABSTAIN:
                r.outcome = "abstained"
            elif not verdict:
                r.outcome = "wrong"
            elif r.outcome not in ("passed_first", "self_healed"):
                r.outcome = "passed_first" if r.attempts <= 1 else "self_healed"
            if r.before_review and isinstance(r.solutions[0], dict):
                r.before_review = judge(t, r.solutions[0], 1)
        log.write_text(
            "".join(json.dumps(r.to_json(), default=str) + "\n" for r in done.values()),
            encoding="utf-8",
        )

    executor = make_executor()
    if not asyncio.run(executor.healthcheck()):
        raise SystemExit("Docker is not running")

    def run_one(task: Task) -> Record:
        if args.agent:
            from evals.benchmarks.agent_solver import solve_with_agent

            return solve_with_agent(
                task,
                args.base_url,
                args.model,
                api_key,
                args.reasoning_effort,
                free_form=args.agent == "free",
                show=args.show or "masked",
                solve_twice=args.twice,
            )
        return solve(model, executor, task, reviews=MAX_REVISIONS if args.reflect else 0)

    todo = [t for t in tasks if t.id not in done]
    print(f"{args.benchmark}: {len(tasks)} questions, {len(todo)} to run, model {model.name}")
    with ThreadPoolExecutor(args.workers) as pool, log.open("a", encoding="utf-8") as fh:
        for i, r in enumerate(pool.map(run_one, todo), 1):
            done[r.id] = r
            fh.write(json.dumps(r.to_json(), default=str) + "\n")
            fh.flush()
            print(f"[{i}/{len(todo)}] {r.id}: {r.outcome} ({r.attempts} tries, {r.seconds}s)")

    records = [done[t.id] for t in tasks]
    groups: dict[str, list[Record]] = defaultdict(list)
    for r in records:
        for tag in r.tags:
            groups[tag].append(r)
    summary = summarize(records)
    by_tag = {tag: summarize(rows) for tag, rows in groups.items()}
    text = render(stem, summary, by_tag)
    (out / f"{stem}.md").write_text(text, encoding="utf-8")
    (out / f"{stem}.summary.json").write_text(
        json.dumps({"summary": summary, "by_tag": by_tag}, indent=2) + "\n", encoding="utf-8"
    )
    print("\n" + text)
    if args.reference and summary["solved"] != summary["n"]:
        print("not solved:", [r.id for r in records if r.outcome != "passed_first"])
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
