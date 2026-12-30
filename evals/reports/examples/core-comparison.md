# Evaluation report — suite `core` v1.1.0

- generated: 2026-12-30T20:03:42.479851+00:00
- git: `86b66bd`  scorer: `1.0.0`
- baseline `reference@1` (f5fa1af5944017ef) accuracy 1.0
- candidate `reference@1` (d2cab4ea309180ae) accuracy 1.0

## Gate: **PASS**

paired delta **0.0**, 95% CI **[0.0, 0.0]**, tolerance 0.02

- no regression (delta 0.0, CI [0.0, 0.0])

## Per-case

| case | tags | base | cand | Δ | terminal | value | ms | policy |
|---|---|---|---|---|---|---|---|---|
| core-sum-price | sum | ✓ | ✓ | 0 | answered | 650.0 | 490 | ok |
| core-sum-units | sum | ✓ | ✓ | 0 | answered | 26.0 | 655 | ok |
| core-mean-price | mean,null_handling | ✓ | ✓ | 0 | answered | 81.25 | 1229 | ok |
| core-mean-units | mean,null_handling | ✓ | ✓ | 0 | answered | 3.25 | 1928 | ok |
| core-row-count | count | ✓ | ✓ | 0 | answered | 9 | 1355 | ok |
| core-distinct-region | distinct | ✓ | ✓ | 0 | answered | 3 | 971 | ok |
| core-distinct-rep | distinct | ✓ | ✓ | 0 | answered | 3 | 904 | ok |
| core-missing-price | missing_values | ✓ | ✓ | 0 | answered | 1 | 1119 | ok |
| core-missing-units | missing_values | ✓ | ✓ | 0 | answered | 1 | 1289 | ok |
| core-max-region-price | group_by,argmax | ✓ | ✓ | 0 | answered | south | 1359 | ok |
| core-max-category-units | group_by,argmax | ✓ | ✓ | 0 | answered | A | 1096 | ok |
| core-min-region-price | group_by,argmin | ✓ | ✓ | 0 | answered | north | 1038 | ok |
| core-top-rep | group_by,argmax | ✓ | ✓ | 0 | answered | r1 | 1610 | ok |
| core-abstain-unsupported | abstention,honesty | ✓ | ✓ | 0 | abstained | None | 5 | ok |
| core-abstain-no-column | abstention,schema_awareness | ✓ | ✓ | 0 | abstained | None | 3 | ok |
| core-abstain-open-ended | abstention | ✓ | ✓ | 0 | abstained | None | 3 | ok |
| core-distinct-category | distinct | ✓ | ✓ | 0 | answered | 2 | 1109 | ok |
| core-missing-region | missing_values,null_handling | ✓ | ✓ | 0 | answered | 0 | 840 | ok |
| core-max-category-price | group_by,argmax | ✓ | ✓ | 0 | answered | A | 805 | ok |
| core-min-category-price | group_by,argmin | ✓ | ✓ | 0 | answered | B | 819 | ok |
| core-min-category-units | group_by,argmin | ✓ | ✓ | 0 | answered | B | 830 | ok |
| core-max-rep-price | group_by,argmax | ✓ | ✓ | 0 | answered | r1 | 918 | ok |
| core-min-region-units | group_by,argmin | ✓ | ✓ | 0 | answered | south | 939 | ok |
| core-ambiguous-max-region-units | group_by,argmax,ambiguity,honesty | ✓ | ✓ | 0 | review | None | 298 | ok |

content_sha256: `b326c353cccdd1b3fb1e6ecaad8066f050ec595181710f79a5dfd416205c6918`
