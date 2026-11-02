# Gate A analysis: Haiku 4 vs 8 candidates

runs dir `/Users/c.c/Desktop/Papers/ASTRA/astra-takehome/q3_v3/runs`; not yet run: ['A4', 'B4', 'A5', 'B5']

| run | status | audit | completed | PUBLIC | validation | est $ | valid rate | last impr. gen | seed champ |
|---|---|---|---|---|---|---|---|---|---|
| A_haiku_c4_r1 | success | PASS | True | -0.018818 | -0.019111 | 0.3719 | 1.00 | 11 | False |
| B_haiku_c8_r1 | success | PASS | True | -0.014905 | -0.015428 | 0.8102 | 1.00 | 10 | False |
| A_haiku_c4_r2 | success | PASS | True | -0.016598 | -0.016887 | 0.4113 | 1.00 | 9 | False |
| B_haiku_c8_r2 | success | PASS | True | -0.015395 | -0.015812 | 0.8249 | 0.99 | 11 | False |
| A_haiku_c4_r3 | success | PASS | True | -0.012362 | -0.012220 | 0.4536 | 1.00 | 11 | False |
| B_haiku_c8_r3 | success | PASS | True | -0.013005 | -0.013074 | 0.7767 | 0.97 | 11 | False |

## Completion (formal failures are outcomes of their arm)

- A: planned 5, attempted 3, completed 3, failed 0, not run 2; completion rate 1.00, failure rate 0.00
- B: planned 5, attempted 3, completed 3, failed 0, not run 2; completion rate 1.00, failure rate 0.00

## Primary (planned numeric comparison): PENDING

- planned runs still missing (interim); no failure so far (6 of 10 planned runs present)

## SURVIVOR-CONDITIONED SECONDARY: completed runs only

PUBLIC:
- A: n 3, median -0.016598, mean -0.015926, min -0.018818, max -0.012362, q1 -0.017708, q3 -0.014480, iqr +0.003228
- B: n 3, median -0.014905, mean -0.014435, min -0.015395, max -0.013005, q1 -0.015150, q3 -0.013955, iqr +0.001195
- effect B−A: median +0.001693, mean +0.001491
- permutation (mean diff): p = 0.5000 over 20 relabellings
- bootstrap 95% CI, median diff: [-0.003033, +0.005813]

fresh validation (seed 300):
- A: n 3, median -0.016887, mean -0.016073, min -0.019111, max -0.012220, q1 -0.017999, q3 -0.014554, iqr +0.003445
- B: n 3, median -0.015428, mean -0.014771, min -0.015812, max -0.013074, q1 -0.015620, q3 -0.014251, iqr +0.001369
- effect B−A: median +0.001460, mean +0.001302
- permutation (mean diff): p = 0.5000 over 20 relabellings
- bootstrap 95% CI, median diff: [-0.003591, +0.006037]

## EXPLORATORY: failed runs contribute their last-completed-generation best (re-scored); NOT champions

- not applicable: no formal failure

estimated cost of these runs: $3.6487 (settled cost unknown)
