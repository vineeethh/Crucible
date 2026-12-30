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

`--reflect` is the baseline without Crucible: one prompt, then the model sees its own
result and may correct its program, up to twice. It is never told whether it was right.
It sees masked data like the agent. Use it with `--reasoning-effort medium` for a
reflective LLM, and give the agent the same effort for a fair comparison. The report
says how many answers the review corrected and how many it spoiled.

```bash
uv run python -m evals.benchmarks.run messy --openrouter --reflect --reasoning-effort medium
uv run python -m evals.benchmarks.run messy --openrouter --agent free --reasoning-effort medium
```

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
| dabench (257) | 80.2% | 82.9% | 82.5% | 85.2% |
| holdout2 (30), first run | 70.0% | 66.7% | 76.7% | 73.3% |

No difference here is statistically significant (dabench, exact sign test:
p = 0.28 and 0.23). Seeing more of the data helped both more than the agent's
extra steps did. The agent was improved after some dabench failures were read,
so its dabench scores are slightly flattering. The dabench figures in this and
the next two sections were regraded after a grader fix (see "Wrong answers that
nothing flagged"), which added 1 to 2 questions to every run.

### Solving twice

Every answer of the `--twice` runs was recorded, and rules for a disagreement
were compared on those same answers, so the choice of rule is not yet confirmed
on new data. The three messy sets are counted at both `--show` levels.

| Rule | dabench: right / wrong / declined | messy sets: right / wrong / declined |
|---|---|---|
| First answer only | 214 / 34 / 9 | 139 / 9 / 14 |
| A third solution picks one | 212 / 35 / 10 | 136 / 11 / 15 |
| Keep the first only if a third confirms it | 209 / 30 / 18 | 132 / 5 / 25 |
| **Send to review (what `--twice` does)** | 209 / 23 / 25 | 129 / 4 / 29 |

Most wrong answers left are ones both programs gave: one model repeats its own
mistakes.

### Another model for the second program

Other models wrote only the second program, against the same recorded first
answers by DeepSeek (311 questions with sample rows; 39 first answers wrong,
272 right). One run each, no repairs, reasoning off.

| Second program by | Wrong caught | Right sent to review | Right when answered |
|---|---|---|---|
| DeepSeek V4.1 Flash (same model) | 15 of 39 | 10 of 272 | 91.6% |
| GPT-6 Luna | 17 of 39 | 24 of 272 | 91.9% |
| Claude Haiku 5.5 | 13 of 39 | 21 of 272 | 90.6% |
| Qwen4 35B A3B | 12 of 39 | 20 of 272 | 90.3% |

So the second program stays with the same model: another one at
least doubles the needless reviews for about the same number of catches. No
model flagged 15 of the 39 wrong answers.

### Wrong answers that nothing flagged

Before the grader fix there were 17. Each was read, and the 16 from dabench were
recomputed with separate code. Only one is a clear mistake in the analysis.

| What happened | Questions | Which |
|---|---|---|
| Right, misread by our grader (`true` for "true", `null` for "nan"); fixed | 2 | 554, 668 |
| Right value, wrong shape: a bare value, or one nested too deep | 7 | 25, 57, 69, 324, 492, 658, 729 |
| The published label contradicts the question or the file | 5 | 8, 273, 361, 572, 662 |
| Label not reproduced; our figures hold when blank cells are dropped | 2 | 297, 300 |
| Real mistake: loans lost in a join nobody asked for, "still out" not seen as unreturned | 1 | holdout2 library-unreturned |

The labels in the third row: 8 uses the sample deviation where the question asks
for the population one; 273 is a cut-off `[`; 361 says 0 outliers where there are
97; 572 gives a full date where the format asks for YYYY-MM; 662 says 1.31 where
the median is 1.301.

Shape mistakes still count as wrong, for both solvers. Counting them as right would
give 87.5% for the agent and 83.7% for one prompt (dabench, sample rows).

### Answer names (27 December 2026)

The planner now lists the names the question gives to its values, the coder is
told them, and `fit_names` corrects the wrapping of the answer, never a value. A
plan may also list a column its steps create. The first rerun had fixed the
shapes but lost as many answers elsewhere: four to that column check and two to
forgotten rounding. Both were corrected and everything was run once more:

| Solved by the agent | Words, before | Words, after | Samples, before | Samples, after |
|---|---|---|---|---|
| dabench (257) | 213 | 221 (86.0%) | 219 | 220 (85.6%) |
| messy (27) | 27 | 26 | 27 | 27 |
| holdout (24) | 21 | 21 | 22 | 23 |
| holdout2 (30), European files included | 20 | 25 | 22 | 25 |

With words, one prompt solves 206 of 257 on dabench (80.2%, p = 0.006), or 209 if its
shape mistakes are forgiven (p = 0.02). With samples it solves 212 (p = 0.15), or 215
(p = 0.38). The fixes were made after reading failures on these same questions,
and only the agent was tuned, so this is not a fair win yet. That needs unseen questions.

The dabench run with samples twice died part-way with `memory allocation of 64
bytes failed` in the host process, at different questions. The cause is not known;
reading the files over and over did not reproduce it. Results are saved per question,
so running again without `--fresh` resumes. Check the exit code of long runs.

### European files

`crucible.domain.standard_csv` rewrites files separated by ";", tabs or "|", and
their decimal commas, before anything reads them. The four holdout2 questions on
such a file were refused before. Now the agent gets 24 of 24 (three runs at each
`--show` level), and so does one prompt, which is told the same facts about the
raw file. The table above keeps the first run. These questions prompted the
change, so they show that it works, not how well it does on unseen files.

### What the model may see (28 December 2026)

The app hides category labels and other words by default (`AGENT_DATA_SHOWN=formats`,
here `--show masked`). Before this, no recent run had measured that setting. A
live test of it gave a wrong median: `39k` was shown as `9a`, the model took it for
"missing", and the helper's `ignore=` let it drop 31 of 100 values unreported. Now
units next to a number stay readable, dropped values are always listed, and a
person decides if more than 5% of a column's values were dropped with digits in
them.

| Solved by the agent | Hidden, before | Hidden, after | Words, before | Words, after |
|---|---|---|---|---|
| dabench (257) | 214 | 219 (85.2%) | 221 | 220 (85.6%) |
| messy (27) | 27 | 25 | 26 | 26 |
| holdout (24) | 15 | 20 | 21 | 23 |
| holdout2 (30) | 20 | 22 | 25 | 24 |

One run each; no single row is a significant change. The two messy questions lost
came from a yes/no column written ten ways. After a clearer note they were right
20 times out of 20 (17 before); the table was not rerun with it.

These sets were all used for development, so the numbers flatter the agent.

### Against a reflective LLM (30 December 2026)

DeepSeek V4.1 Flash, masked data, one run each. "Reflective" is `--reflect
--reasoning-effort medium`. The other two columns have reasoning off.

**The run is incomplete.** The API key reached its spending limit during dabench, so
the reflective model has 274 of 338 questions, and the agent with reasoning on has none
of dabench. Only questions that every compared version completed are counted.

| 274 questions | One prompt | Agent | Reflective |
|---|---|---|---|
| Solved | 218 | 229 | 229 |
| of 197 on dabench | 162 | 166 | 159 |
| of 77 on the three messy sets | 56 | 63 | 70 |
| Wrong | 39 | 35 | 35 |
| Declined although an answer exists, or crashed | 17 | 10 | 10 |
| Tokens | 0.29 million | 0.72 million | 8.83 million |
| Seconds per question, mean | 2.9 | 4.3 | 106 |

Exact sign tests on the 274: agent against reflective p = 1, agent against one prompt
p = 0.10, reflective against one prompt p = 0.08. Reflection did clearly better than one
prompt on the messy sets (16 questions gained, 2 lost, p = 0.001), but not on dabench.

About 94% of the reflective model's tokens are its output, mostly thinking, and a tenth of the
questions used 44% of them. The median dabench question took 28 s, against 4 s for the agent.
Times are approximate: the arms ran with 6 or 8 workers.

With reasoning on for both, 73 questions from the messy sets can be compared:

| 73 questions | One prompt | Agent | Agent, reasoning on | Reflective |
|---|---|---|---|---|
| Solved | 54 | 59 | 64 | 67 |
| Wrong | 11 | 11 | 9 | 3 |

The last two do not differ significantly (p = 0.51). All 11 questions that should be
declined were declined by one prompt and by the agent, so they are too easy to separate
the versions. The agent was tuned on all these sets, which flatters it.

### Crashes on Apple computers

Long runs died now and then with `memory allocation of 64 bytes failed` or a
segmentation fault, always under an Intel (x86_64) Python on an Apple chip, which
polars warns about. The same code on an arm64 Python has not crashed in about 870
questions. The cause is not proven, but use an arm64 Python on such a computer:
`uv run python -c "import platform; print(platform.machine())"`.

## Limits

- 27 questions is a small set; read the confidence intervals.
- Public benchmarks may be in a model's training data. The messy set is not.
- DS-1000 tests run in the same process as the model's code, as upstream does.
- By default a model sees column names, types and null ratios, not cell values,
  as in the product. Scores are therefore not comparable with published leaderboards.
- DABench has no published solutions, so `--reference` cannot check it.
