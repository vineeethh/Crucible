# Crucible: task list for the two of us

**Goal:** a working AI data-analysis agent, plus experiments that answer one question:
*do automatic checking and self-correction make the answers more reliable, and at what cost?*

Not now: cloud deployment, microVMs, scaling, extra security, new pages.

Setup steps are in `docs/operations/local-development.md`, under "Run the whole app".

## Already fixed (24 Dec 2026)

- Runs no longer crash when the agent records its checking and revision steps.
- Sums and averages of normal price columns are answered instead of being stuck in review.
- Approving a run on the Reviews page now gives the answer. Before, it was treated as a rejection.
- Storage works again on a new machine, and its ports can be changed in `.env`.

## Together, before splitting

- [ ] Both clone https://github.com/vineeethh/Crucible. The repo is public, so never commit `.env` or API keys.
- [ ] Both run the app and get an answer to a question in the browser.
- [ ] Agree on the question types the agent will support: totals, averages, counts, filters, dates, top N, group by, two-step questions, and questions it must refuse.
- [ ] Decide who is Person A and who is Person B.

## Person A: agent and app

**Your folders:** `packages/agent` (except `models/openai_compat.py` and `models/registry.py`), `packages/execution`, `apps/worker`, `apps/web/app/runs`

- [x] **A1. Filters.** "Total shipping_cost where region is East" must give 7,535.24, not 33,132.21.
  - `models/codegen.py` ignores the filter for everything except counts.
  - It also compares numbers as text, so `quantity > 9` gives 1 instead of 112.
  - The planner prompt in `prompts.py` never tells a real model that filters exist. Add the field and an example.
- [ ] **A2. Refuse instead of ignoring.** If part of a question isn't understood, the agent must refuse. "How many orders in March?" currently returns all 1,212 rows.
- [ ] **A3. On/off switches (Person B needs these).** Let an experiment turn off self-repair, and separately turn off all checks. Start from `run_to_completion` in `evaluate.py`.
- [ ] **A4. Dates.** Support month, year and date-range filters. "Orders in March" must give 106.
- [ ] **A5. Parquet.** Uploads work, but questions fail because the generated code always reads CSV.
- [ ] **A6. Table answers.** The run page shows `[object Object]`. Show a real table.
- [ ] **A7. Two-step questions.** For example, "top 3 products in the West": filter first, then rank.
- [ ] **A8. Clean checks.** Make `make check` pass. Most of the type errors are in `models/fake.py`.

**Done when:** every example above gives the right answer in the browser and has a test.

## Person B: AI models and experiments

**Your folders:** `packages/agent/src/crucible/agent/models/openai_compat.py` and `registry.py`, `packages/evaluation`, `evals`, `datasets`, `apps/web/app/evaluations`, `apps/web/lib/evals.ts`

- [ ] **B1. Connect a real model.** Set `LLM_PROVIDER=openrouter` and the `OPENROUTER_*` values in `.env`, then ask a question in the browser. Add one or two more models later.
- [ ] **B2. Check the usage limits first.** 100 questions x 3 models x 5 versions x 3 repeats is 4,500 runs, most needing 2-3 model calls. Our own notes found a free limit of 50 calls a day. Choose between paid credit, a model running on our own computer, or a smaller experiment.
- [ ] **B3. Datasets.** Choose 2-3 real public datasets. Save the source link and licence for each.
- [ ] **B4. Questions.** Write about 100, covering every agreed type, with about 20 that must be refused. Calculate each answer with a separate script, never with the agent. Follow the format in `evals/suites/`.
- [ ] **B5. "No code" version.** The model answers directly from the data, without running code. This is the simplest comparison.
- [ ] **B6. Experiment runner.** Run each model on the five versions below. Save accuracy, confident wrong answers, correct refusals, time and cost.
- [ ] **B7. Repair the existing suites.**
  - `adversarial` won't load, because its file fingerprint was made with Windows line endings.
  - `employee-performance` is blocked by two questions the agent should have refused. Retest after A2.
- [ ] **B8. Evaluations page.** Show the real results. It is empty now because `evals/reports/examples/` is missing.
- [ ] **B9. Charts and analysis.** 3-4 charts, and a short explanation of the main causes of failure.

| Version | Runs code | Self-repair | Reviews its own answer | Crucible's checks |
|---|---|---|---|---|
| 1. Direct answer | No | No | No | No |
| 2. Basic agent | Yes | No | No | No |
| 3. With repair | Yes | Yes | No | No |
| 4. Reflective LLM (reasoning on, no Crucible) | Yes | Yes | Yes | No |
| 5. Full system | Yes | Yes | No | Yes |

Version 4 answers the question "why not just use a reflective LLM?". Run version 5 with
reasoning on as well, or the comparison also measures reasoning. In `evals/benchmarks`,
version 4 is `--reflect --reasoning-effort medium`.

**Done when:** one command produces the results table, and all answers were checked independently.

## Where we depend on each other

| Needed by | What | From | By |
|---|---|---|---|
| B | Agreed question types | Both | Week 1 |
| B | Correct filters and refusals (A1, A2) | A | Week 2 |
| B | On/off switches (A3) | A | Week 2 |
| A | Wrong answers found with real models | B | From week 3 |

## Timeline

This is a target, assuming about 15 hours a week each. Move the dates to fit our real deadline and exams.

| Week | Person A | Person B |
|---|---|---|
| 1 (28 Dec - 2 Jan) | Shared setup, A1 | Shared setup, B1, B2 |
| 2 (4 - 9 Jan) | A2, A3 | B3, first 40 questions |
| 3 (11 - 16 Jan) | A4, A5 | Finish B4, B5 |
| 4 (18 - 23 Jan) | A6, A7 | B6, small trial run |
| 5 (25 - 30 Jan) | A8, fix trial failures | B7, B8 |
| 6 (1 - 6 Feb) | **No new features.** Help analyse failures | Final experiments, B9 |
| 7 (8 - 13 Feb) | Report: design and implementation | Report: literature, experiments, results |
| 8 (15 - 20 Feb) | Slides, demo, viva practice | Slides, demo, viva practice |

**If we have only 4-5 weeks:** skip A5, A7 and B8, and use one dataset, two models and 50 questions. Keep B5, B6 and B9.

## Working rules

- One branch per task. Open a pull request, and the other person reviews it.
- Merge every 2-3 days, not at the end.
- Run the tests before every merge.
- Tell the other person before changing a file in their folders.

## Report and viva

- [ ] Check every number in the report against the final code. The routing cost result uses synthetic prices, so say so or measure it again with real ones.
- [ ] Read all 10 research papers and check our summaries and citations against them.
- [ ] Prepare a demo with one correct answer, one refusal, one mistake caught by a check, and one human review.
- [ ] Each person can explain the whole flow, and their own half in detail.
