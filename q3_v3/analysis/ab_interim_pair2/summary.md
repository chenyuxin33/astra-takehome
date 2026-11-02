# Gate A analysis: Haiku 4 vs 8 candidates

runs dir `/Users/c.c/Desktop/Papers/ASTRA/astra-takehome/q3_v3/runs`; not yet run: ['A3', 'B3', 'A4', 'B4', 'A5', 'B5']

| run | status | audit | completed | PUBLIC | validation | est $ | valid rate | last impr. gen | seed champ |
|---|---|---|---|---|---|---|---|---|---|
| A_haiku_c4_r1 | success | PASS | True | -0.018818 | -0.019111 | 0.3719 | 1.00 | 11 | False |
| B_haiku_c8_r1 | success | PASS | True | -0.014905 | -0.015428 | 0.8102 | 1.00 | 10 | False |
| A_haiku_c4_r2 | success | PASS | True | -0.016598 | -0.016887 | 0.4113 | 1.00 | 9 | False |
| B_haiku_c8_r2 | success | PASS | True | -0.015395 | -0.015812 | 0.8249 | 0.99 | 11 | False |

## Completion (formal failures are outcomes of their arm)

- A: planned 5, attempted 2, completed 2, failed 0, not run 3; completion rate 1.00, failure rate 0.00
- B: planned 5, attempted 2, completed 2, failed 0, not run 3; completion rate 1.00, failure rate 0.00

## Primary (planned numeric comparison): PENDING

- planned runs still missing (interim); no failure so far (4 of 10 planned runs present)

## SURVIVOR-CONDITIONED SECONDARY: completed runs only

PUBLIC:
- A: n 2, median -0.017708, mean -0.017708, min -0.018818, max -0.016598, q1 -0.018263, q3 -0.017153, iqr +0.001110
- B: n 2, median -0.015150, mean -0.015150, min -0.015395, max -0.014905, q1 -0.015272, q3 -0.015028, iqr +0.000245
- effect B−A: median +0.002558, mean +0.002558
- permutation (mean diff): p = 0.3333 over 6 relabellings
- bootstrap 95% CI, median diff: [+0.001204, +0.003913]

fresh validation (seed 300):
- A: n 2, median -0.017999, mean -0.017999, min -0.019111, max -0.016887, q1 -0.018555, q3 -0.017443, iqr +0.001112
- B: n 2, median -0.015620, mean -0.015620, min -0.015812, max -0.015428, q1 -0.015716, q3 -0.015524, iqr +0.000192
- effect B−A: median +0.002379, mean +0.002379
- permutation (mean diff): p = 0.3333 over 6 relabellings
- bootstrap 95% CI, median diff: [+0.001076, +0.003683]

## EXPLORATORY: failed runs contribute their last-completed-generation best (re-scored); NOT champions

- not applicable: no formal failure

estimated cost of these runs: $2.4183 (settled cost unknown)
