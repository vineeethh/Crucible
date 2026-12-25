# A1 Filters: handoff log

Written 24 Dec 2026, about 22:56. A new session should read this file first, then `a1-filters-agents.md` only if needed.

## Project context

- The user is **Person A** (agent and app, tasks A1-A8 in `TASKS.md`). Their teammate is Person B (models and experiments).
- Goal: a simple working baseline first. No extra security or scaling.
- Repo: https://github.com/vineeethh/Crucible (public). `main` is at `b745fd0` and already holds the shared fixes.

## State of A1

Branch `feature/a1-filters`, local only. **Nothing is committed or pushed.** The user wants to approve before any push.

| Step | State |
|---|---|
| Contract change in `schemas.py` | Done |
| Code generator, planner, prompts, tests (Agents 1-4) | Done |
| Full checks after round 1 | Passed |
| Review (Agent 5) | Done, found confident wrong answers |
| Fix weak tests (Agent 1) | Done |
| Fix planner (Agent 2) | **Was still running when this was written.** `models/fake.py` was last changed at 22:54 |
| Re-check, commit | To do |

At the time of writing, `tests/unit` and `tests/sandbox/test_filters.py` all passed. That does not prove the planner fixes are complete.

Changed files: `schemas.py`, `models/codegen.py`, `models/fake.py`, `prompts.py`, `provenance.py` (under `packages/agent/src/crucible/agent/`), and new tests `tests/unit/test_filter_{codegen,planner,prompts}.py` and `tests/sandbox/test_filters.py`.

## Review findings the planner must handle

On `datasets/shipments_2024_v1.csv`. Each should give the right answer or refuse.

| Problem | Example questions |
|---|---|
| Extra words become part of the value, count gives 0 | "where region is East please?", "where status is Delivered today?", "...so far?", "...last month?", "region is the East?" |
| Negation gives the opposite answer | "don't have status is Delivered", "except those where region is East", "without status is Delivered" |
| Second condition dropped | "shipping_cost for CargoPro where region is East", "How many Delivered shipments where region is East?" |
| Clause not recognised, all rows used | "with a quantity of more than 9", "with more than 9 quantity", "with status equal to Delivered" |
| "at least" read as "least" | "a unit_price of at least 100" |
| `when` / `if` / bare `with` | "when status is Delivered", "if region is East", "with status Delivered" |

## To finish A1

1. Start Docker. `export POLARS_SKIP_CPU_CHECK=1`.
2. Try the questions above yourself. A small planner fix can be made directly; no need for agents.
3. Run:
   ```bash
   uv run pytest tests/unit tests/sandbox -q
   uv run ruff check .        # 8 old errors, add none
   uv run mypy                # 34 errors before A1, 32 after round 1
   uv run lint-imports
   ```
4. Run the evaluations for `core-v1.1.0`, `retail-v1.0.0` and `retail-orders-v0.1.0`. All must say `gate=pass`:
   ```bash
   uv run python -m crucible.evaluation run --suite evals/suites/core-v1.1.0.yaml --baseline evals/baseline.json --executor docker --out evals/reports
   ```
   Baselines for the others: `baseline-retail.json`, `baseline-retail-orders.json`.
   `adversarial` (file fingerprint error) and `employee-performance` (blocked, accuracy 0.8571 after round 1, 0.8095 before) failed already. That is task B7.
5. Tick A1 in `TASKS.md`. Commit on the branch as separate commits: plan and contract, code generator, planner, prompts, tests.
6. Report the 19 acceptance answers, then ask the user before pushing or merging.

## Known limits to report to the user

- Questions must name the column: "for East region" still sums all rows (task A2).
- "How many distinct customer_id?" counts `shipment_id`, and "by customer_segment" groups by `customer_id`. Both are older bugs on unfiltered questions and need a task.
- `!=` leaves out rows where the filter cell is empty. The plan does not say whether it should.
- Text matching is case-sensitive, on purpose.
- Filtered prompts have not been tried with a real model (Person B).
- If a real model's program omits `columns_used`, the filter column may not be listed last.

## Next tasks after A1

A2 (refuse unclear questions), then A3 (switches to turn self-repair and checks off). B needs both by the end of week 2.

## Update after Agent 2 finished (supersedes the "still running" row above)

All planner fixes are in and each review example is a test. Still uncommitted.

Checks run by the Lead:

- unit + sandbox: 531 passed in 110.64s (0:01:50)
- mypy: Found 32 errors in 2 files (checked 111 source files)
- ruff: Found 8 errors.
- evals:
core-v1.1.0: gate=pass delta=0.0 ci=[0.0, 0.0] accuracy=1.0
retail-v1.0.0: gate=pass delta=0.0 ci=[0.0, 0.0] accuracy=1.0
retail-orders-v0.1.0: gate=pass delta=0.0 ci=[0.0, 0.0] accuracy=1.0

Still gets through (report to the user): "status is Delivered Late" answers 0; "How many Delivered shipments?" and "How many shipments are Delivered?" count all rows (A2); "with notes where region is East" ignores "with notes".

Stricter than contract rule 7: unfiltered questions with for/in/from/has or a number plus an unknown word now refuse. Four suite questions now abstain; multi-word values such as "office supplies" need quotes unless capitalised. Ask the user to accept this.

Left to do: try a few review examples, tick A1 in TASKS.md, commit, show the 19 answers, ask before pushing.
