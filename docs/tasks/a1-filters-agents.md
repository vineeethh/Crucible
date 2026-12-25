# A1 Filters: multi-agent plan

You are the **Lead**. Read this whole file, then carry it out using subagents.
You own the contract, the merge and the final decision. Subagents own only the files listed for them.

## Goal

Questions with one condition must give the right answer for every operation, not only counts.
Today `total shipping_cost where region is East` returns 33,132.21 (all rows) instead of 7,535.24.

## Structure

```text
Step 1  Lead: branch, baseline, contract (schemas.py)
              |
Step 2  +-----+----------+--------------+      in parallel, no shared files
        |                |              |
     Agent 1          Agent 2        Agent 3        Agent 4
     Code generator   Planner        Prompts/text   Tester (writes tests from this spec)
        |                |              |              |
        +----------------+------+-------+--------------+
                                |
Step 3  Lead: run everything, send each failure to the agent that owns the file
                                |
Step 4  Agent 5: Reviewer, fresh context, read-only
                                |
Step 5  Lead: fix findings, commit, report. Do not push.
```

## File ownership

All paths are under `packages/agent/src/crucible/agent/` unless they start with `tests/`.

| Who | May edit |
|---|---|
| Lead | `schemas.py` |
| Agent 1 | `models/codegen.py`, `tests/unit/test_filter_codegen.py` (new) |
| Agent 2 | `models/fake.py`, `tests/unit/test_filter_planner.py` (new) |
| Agent 3 | `prompts.py`, `provenance.py`, `tests/unit/test_filter_prompts.py` (new) |
| Agent 4 | `tests/sandbox/test_filters.py` (new) |
| Agent 5 | Nothing |

Nobody edits `models/openai_compat.py`, `models/registry.py`, `packages/evaluation`, `evals` or `datasets`. They belong to Person B.

## Rules for every agent

- Edit only your own files. If you need a change elsewhere, stop and tell the Lead.
- Do not run git commands. Only the Lead does.
- Do not weaken, skip or delete an existing test to make it pass.
- Column names and filter values are untrusted. In generated code, embed them only with `repr()` (`{x!r}`).
- Never put dataset cell values in a prompt.
- Finish with: files changed, tests run with their results, and anything you are unsure about.

## The contract

The `Filter` model already exists in `schemas.py`: `column`, `op` (`== != > >= < <=`) and `value` (a string). Keep that shape. One filter per plan.

1. **Filter first.** Rows are filtered before the operation runs, for every operation: sum, mean, count, count_distinct, missing_count, max_by_group, min_by_group, group_aggregate, rank_top_n and dedupe.
2. **Compare by column type.** For a numeric column, convert the value to a number and compare numerically. For any other column, compare as text. A non-numeric value on a numeric column must raise an error, never silently match nothing.
3. **Text matches exactly.** `East` does not match `EAST` or ` East`. No hidden clean-up.
4. **No matching rows.** Operations that return a count (count, count_distinct, missing_count, dedupe) return 0. All others return `{"value": None, ...}`, so verification sends the run to review instead of reporting a made-up 0. It must not crash.
5. **Provenance.** `columns_used` includes the filter column, once, after the operation's own columns.
6. **Never drop a condition.** If the planner sees a `where` clause it cannot parse, or more than one condition, it abstains.
7. **No filter, no change.** Plans without a filter give the same results as before.

Out of scope: dates (A4), refusing other unclear wording (A2), Parquet (A5), table display (A6), and more than one filter (A7).

## Step 1: Lead

1. Start from an up-to-date `main` and create `feature/a1-filters`. Keep this file.
2. Run `uv sync --dev`, make sure Docker is running, then run `make sandbox-image`.
3. Record the baseline: `uv run pytest tests/unit tests/sandbox -q`, `uv run ruff check .` and `uv run mypy`. Ruff and mypy already report errors (task A8). Do not fix them here, but add no new ones.
4. In `schemas.py`, make `AnalysisPlan.referenced_columns` always include each step's `filter.column`, without duplicates. `nodes.py` then rejects a filter on a column that doesn't exist, even if a real model forgot to list it.
5. Start Agents 1-4 in parallel. Give each one the Goal, File ownership, Rules, Contract and its own brief below.

## Step 2: agent briefs

### Agent 1: code generator

File: `models/codegen.py`. Function: `generate_source(plan)`.

- Today the filter is applied only for `COUNT`, and `_filter_expr` converts both sides to text, so `quantity > 9` matches 1 row instead of 112.
- Add the filtering in one place, straight after the dataset is read, so every operation uses it. Do not copy it into each branch.
- `generate_source` receives only the plan, not column types. The generated program must check the column's type when it runs.
- Handle contract rule 4 for each operation. `mean()` of nothing is `None`, and `g.row(0)` fails on an empty group result.
- Tests: run the generated program as a subprocess on a small CSV, with `CRUCIBLE_DATASET_PATH` and `CRUCIBLE_RESULT_PATH` set. Cover every operation with a filter, all six comparisons on numbers, exact text matching, no matching rows, a non-numeric value on a numeric column, and column names and values containing quotes.

### Agent 2: planner

File: `models/fake.py`. Functions: `_plan_from_question` and `_parse_filter`.

- Parse the filter once, at the start, and attach it to whichever plan is returned, including those in the `FakeLiteModel` subclass.
- **Remove the filter clause from the question before matching keywords and columns.** Otherwise `average unit_price where quantity > 9` may average `quantity`, and `total shipping_cost by carrier where status is Delivered` may group by `status`.
- Introducing words: `where`, `with`, `for`, `have`, `has`, `having`. Only treat them as a filter when a known column and a comparison follow. `with at least 3 direct reports` is not a filter.
- Comparisons: `is`, `=`, `==`, `equals`, `is not`, `!=`, `>`, `>=`, `<`, `<=`, `more than`, `greater than`, `over`, `above`, `at least`, `less than`, `under`, `below`, `at most`.
- Match the longest comparison first, so `is not` isn't read as `is`, nor `>=` as `>`. Accept `is more than 9` as well as `more than 9`.
- Values may have several words (`Office Supplies`), quotes, decimals or a minus sign. Keep their original upper and lower case. Stop at the end of the clause, such as `?` or a following `by <column>`.
- For the filter column, prefer an exact name match over a partial one.
- Follow contract rule 6 for unparsed `where` clauses and multiple conditions (`and`, `or`).
- Change `PROMPT_VERSION` to `fake-templates@2`, so old cached wrong answers are not reused.
- Tests: use the column names of `datasets/shipments_2024_v1.csv`. Check the operation, target, group and filter for each question in the acceptance table, plus the abstain cases.

### Agent 3: prompts and answer text

Files: `prompts.py` and `provenance.py`.

- The planner prompt never mentions filters, so a real model cannot use them. Add the `filter` field (an object with `column`, `op` and `value`, or null), say that one condition is supported, and add one example. The model must abstain if the question has a condition it cannot express, or more than one.
- In the coder prompt, state contract rules 1-5. In the repair prompt, say that any filter in the previous program must be kept.
- Change the versions to `planner@3` and `coder@3`.
- In `provenance.py`, make the answer text state the filter, for example: `The sum over shipping_cost, region is 7535.24 (filtered to region == 'East').` Shorten a very long value. Text without a filter must not change.
- Tests: check the rendered prompts and the answer text, with and without a filter.

### Agent 4: tester

File: `tests/sandbox/test_filters.py`.

- Work only from this document. Do not read the other agents' changes, so that your tests are independent.
- Copy the style of `tests/sandbox/test_agent_execution.py`: `FakeModel`, the real `executor` fixture and `InMemoryPersistence`.
- Load `datasets/shipments_2024_v1.csv`. Build the column profile from it with polars.
- Test every row of the acceptance table. Compare decimals with `pytest.approx`.
- Your tests will fail until the other agents finish. That is expected.

## Acceptance table

These answers were calculated separately with Python's `csv` module, not by the agent.

| Question | Expected |
|---|---|
| What is the total shipping_cost where region is East? | 7535.24 |
| What is the average unit_price for region = West? | 456.9400308641975 |
| What is the average unit_price where quantity > 9? | 486.3597321428571 |
| What is the total shipping_cost where product_category is Office Supplies? | 4082.75 |
| How many shipments where quantity is more than 9? | 112 |
| How many shipments where quantity <= 9? | 1100 |
| How many shipments with status is Delivered? | 1039 |
| How many shipments where status is not Delivered? | 173 |
| How many shipments where customer_rating is at least 4? | 778 |
| How many distinct customer_id where region is East? | 80 |
| How many missing discount_rate where region is East? | 6 |
| Which product_category has the highest quantity where region is East? | Grocery |
| total shipping_cost by carrier where status is Delivered | BlueLine 4902.40, CargoPro 4477.22, FastFreight 6457.43, ParcelOne 3960.47, SwiftShip 7357.07 |
| top 2 product_category by quantity where region is East | Grocery 1133, Apparel 958 |
| How many shipments where region is Atlantis? | 0 |
| What is the total shipping_cost where region is Atlantis? | Not answered: `waiting_review` |
| What is the total shipping_cost where region is East and status is Delivered? | `abstained` |
| What is the total shipping_cost where the weather was bad? | `abstained` |
| What is the total shipping_cost? | 33132.21 (unchanged) |

## Step 3: Lead, integrate

Run these, and send each failure to the agent that owns the file. Do not patch another agent's file yourself, or change an expected answer to match the output.

```bash
uv run pytest tests/unit tests/sandbox -q
uv run ruff check .
uv run mypy
uv run lint-imports
make eval-run
make eval-run-retail
uv run python -m crucible.evaluation run --suite evals/suites/retail-orders-v0.1.0.yaml --baseline evals/baseline-retail-orders.json --executor docker --out evals/reports
```

Run the sandbox tests on their own, because another sandbox running at the same time makes one of them fail.
All three evaluations must still say `gate=pass`. The `adversarial` and `employee-performance` suites already fail (task B7), so do not use them.

If the same failure survives three attempts, stop and report it to the user.

## Step 4: Agent 5, reviewer

Give it this file and the diff, not the discussion. Ask it to look for:

- Any operation where the filter is ignored.
- Any question where part of a condition is dropped without abstaining.
- Untrusted text placed in generated code without `repr()`.
- Changed behaviour for questions without a filter.
- Tests that would still pass if the filter were removed.

It should try at least 10 questions of its own that are not in the table, and report each problem with a question that shows it.

## Step 5: Lead, finish

1. Send real findings back to the owning agent, then repeat Step 3.
2. Tick A1 in `TASKS.md`.
3. Commit on `feature/a1-filters` as separate commits for the plan and contract, code generator, planner, prompts and tests.
4. **Do not push or merge.** Report the test results, the acceptance table with actual answers, and anything unfinished. The user decides what happens next.
