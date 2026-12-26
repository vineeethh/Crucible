# Benchmarks

Real questions for real models. The suites in `evals/suites/` check that the
platform works; these measure how good a model is on it.

| Name | What it is | Questions | Source |
|---|---|---|---|
| `ds1000` | DS-1000, pandas subset. Code completion with hidden tests; no CSV files | 291 | [xlang-ai/DS-1000](https://github.com/xlang-ai/DS-1000), CC-BY-SA-4.0 |
| `dabench` | InfiAgent-DABench dev set. Questions over 52 real CSV files | 257 | [infiagent/DABench](https://huggingface.co/datasets/infiagent/DABench), Apache-2.0 |
| `messy` | Our own. Six small synthetic datasets with export faults, one of them two files that need a join | 27 | `messy/build.py` |
| `messy-clean` | The same questions and answers on the clean tables | 27 | same |
| `holdout` | Our own, other tables and faults. Studied since, so now a development set | 24 | `holdout/build.py` |
| `holdout2` | Our own. Unseen when first run; studied since | 30 | `holdout2/build.py` |

Third-party data is downloaded, not stored in git. Its revision and SHA-256
hashes are pinned in `sources.json`.

## Run

```bash
uv run python -m evals.benchmarks.download
docker build -f evals/benchmarks/runner.Dockerfile -t crucible-benchmark-runner:local .

# check the harness with known-good solutions, no model needed
uv run python -m evals.benchmarks.run ds1000 --reference --workers 4

# a local model through Ollama
uv run python -m evals.benchmarks.run messy --model qwen3.5:4b --reasoning-effort none

# the real Crucible agent on the same questions
uv run python -m evals.benchmarks.run messy --model qwen3.5:4b --reasoning-effort none --agent free
```

`--openrouter` uses the `OPENROUTER_*` values in `.env`. For another provider pass `--base-url` and put the key in `OPENAI_API_KEY`.
Results go to `evals/reports/benchmarks/` (not in git). An interrupted run
resumes; `--fresh` starts over. `--limit N` takes a fixed random sample.

`--show words` or `--show samples` lets the model see single words and repeated
labels, or those plus five sample rows. It works for one prompt and for the
free-form agent; compare them only at the same level. `--twice` makes the agent
solve each question twice and send it to review if the answers differ.

## Outcomes

| Outcome | Meaning |
|---|---|
| passed first | Correct with the first program |
| self healed | The first program crashed and a repaired one was correct |
| abstained | Declined although an answer exists |
| wrong | Ran cleanly, wrong answer. The dangerous one |
| crashed | Nothing ran within the repair budget (2 repairs, as in the product) |
| model error | No usable reply |

Declining an unanswerable or ambiguous question is correct and counts as
passed. The model is told about crashes only, never that an answer was wrong.

## The messy set

Faults: casing and stray spaces, repeated rows, "₹1,200.50" or "4/5" stored as
text, two date formats, blanks written five ways, fault codes such as 999 and
-9999, ids with leading zeros, ambiguous columns, missing information, and
joins with repeated keys. Rules a file cannot reveal are stated in the question.

Expected answers are computed twice: `gold.py` from the clean tables with the
standard library, and the solutions in `cases.py` from the dirty tables with
pandas. They must agree.

## First results (26 December 2026)

Solved, with no sample rows shown and reasoning off. Full tables are in
`evals/reports/examples/benchmarks/`.

| Benchmark | Qwen 3.5 4B, one prompt | DeepSeek V4.1 Flash, one prompt | DeepSeek V4.1 Flash, Crucible agent |
|---|---|---|---|
| messy-clean (27) | 74% | 96% | 37% |
| messy (27) | 22% | 56% | 11% |
| dabench (257) | not run | 79% | not supported |
| ds1000 pandas (291) | not run | 44% | not supported |

The agent trails one prompt because its plan allows a single operation with a
single condition, so it declines most questions that need more.

## The free-form agent against one prompt (26 December 2026)

DeepSeek V4.1 Flash, reasoning off, one run each. Both see the same description
of the data.

| Solved | One prompt, words | Agent, words | One prompt, samples | Agent, samples |
|---|---|---|---|---|
| dabench (257) | 79.8% | 82.1% | 82.1% | 84.4% |
| holdout2 (30), first run | 70.0% | 66.7% | 76.7% | 73.3% |

No difference here is statistically significant (dabench, exact sign test:
p = 0.36 and 0.31). Seeing more of the data helped both more than the agent's
extra steps did. The agent was improved after some dabench failures were read,
so its dabench scores are slightly flattering.

### Solving twice

Every answer of the `--twice` runs was recorded, and rules for a disagreement
were compared on those same answers, so the choice of rule is not yet confirmed
on new data. The three messy sets are counted at both `--show` levels.

| Rule | dabench: right / wrong / declined | messy sets: right / wrong / declined |
|---|---|---|
| First answer only | 212 / 36 / 9 | 139 / 9 / 14 |
| A third solution picks one | 210 / 37 / 10 | 136 / 11 / 15 |
| Keep the first only if a third confirms it | 207 / 32 / 18 | 132 / 5 / 25 |
| **Send to review (what `--twice` does)** | 207 / 25 / 25 | 129 / 4 / 29 |

Most wrong answers left are ones both programs gave: one model repeats its own
mistakes.

### Another model for the second program

Other models wrote only the second program, against the same recorded first
answers by DeepSeek (311 questions with sample rows; 41 first answers wrong,
270 right). One run each, no repairs, reasoning off.

| Second program by | Wrong caught | Right sent to review | Right when answered |
|---|---|---|---|
| DeepSeek V4.1 Flash (same model) | 15 of 41 | 10 of 270 | 90.9% |
| GPT-6 Luna | 17 of 41 | 24 of 270 | 91.1% |
| Claude Haiku 5.5 | 13 of 41 | 21 of 270 | 89.9% |
| Qwen4 35B A3B | 12 of 41 | 20 of 270 | 89.6% |

So the second program stays with the same model: another one at
least doubles the needless reviews for about the same number of catches. No
model flagged 17 of the 41 wrong answers.

## Limits

- 27 questions is a small set; read the confidence intervals.
- Public benchmarks may be in a model's training data. The messy set is not.
- DS-1000 tests run in the same process as the model's code, as upstream does.
- By default a model sees column names, types and null ratios, not cell values,
  as in the product. Scores are therefore not comparable with published leaderboards.
- DABench has no published solutions, so `--reference` cannot check it.
