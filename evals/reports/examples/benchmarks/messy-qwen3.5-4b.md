# messy-qwen3.5-4b

| Group | n | Solved (95% CI) | passed first | self healed | abstained | wrong | crashed | model error |
|---|---|---|---|---|---|---|---|---|
| all | 27 | 22.2% (11%-41%) | 3 | 3 | 2 | 18 | 1 | 0 |
| ambiguous-column | 1 | 100.0% (21%-100%) | 1 | 0 | 0 | 0 | 0 | 0 |
| blanks | 8 | 12.5% (2%-47%) | 1 | 0 | 1 | 6 | 0 | 0 |
| casing | 10 | 10.0% (2%-40%) | 1 | 0 | 2 | 7 | 0 | 0 |
| date-format | 2 | 50.0% (9%-91%) | 0 | 1 | 0 | 1 | 0 | 0 |
| duplicates | 13 | 7.7% (1%-33%) | 0 | 1 | 1 | 11 | 0 | 0 |
| join | 3 | 33.3% (6%-79%) | 1 | 0 | 0 | 2 | 0 | 0 |
| leading-zeros | 1 | 0.0% (0%-79%) | 0 | 0 | 0 | 1 | 0 | 0 |
| mixed-labels | 1 | 100.0% (21%-100%) | 0 | 1 | 0 | 0 | 0 | 0 |
| number-format | 10 | 0.0% (0%-28%) | 0 | 0 | 2 | 8 | 0 | 0 |
| outliers | 4 | 0.0% (0%-49%) | 0 | 0 | 0 | 4 | 0 | 0 |
| unanswerable | 3 | 33.3% (6%-79%) | 0 | 1 | 0 | 1 | 1 | 0 |

3 of 8 first-attempt crashes were repaired. 28.1 s per question, 37617 tokens in total.
