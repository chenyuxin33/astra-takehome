# Gate A analysis: Haiku 4 vs 8 candidates

runs dir `/Users/c.c/Desktop/Papers/ASTRA/astra-takehome/q3_v3/runs`; not yet run: none

| run | status | audit | completed | PUBLIC | validation | est $ | valid rate | last impr. gen | seed champ |
|---|---|---|---|---|---|---|---|---|---|
| A_haiku_c4_r1 | success | PASS | True | -0.018818 | -0.019111 | 0.3719 | 1.00 | 11 | False |
| B_haiku_c8_r1 | success | PASS | True | -0.014905 | -0.015428 | 0.8102 | 1.00 | 10 | False |
| A_haiku_c4_r2 | success | PASS | True | -0.016598 | -0.016887 | 0.4113 | 1.00 | 9 | False |
| B_haiku_c8_r2 | success | PASS | True | -0.015395 | -0.015812 | 0.8249 | 0.99 | 11 | False |
| A_haiku_c4_r3 | success | PASS | True | -0.012362 | -0.012220 | 0.4536 | 1.00 | 11 | False |
| B_haiku_c8_r3 | success | PASS | True | -0.013005 | -0.013074 | 0.7767 | 0.97 | 11 | False |
| A_haiku_c4_r4 | success | PASS | True | -0.019444 | -0.019873 | 0.4209 | 1.00 | 11 | False |
| B_haiku_c8_r4 | success | PASS | True | -0.013498 | -0.013881 | 0.7497 | 1.00 | 11 | False |
| A_haiku_c4_r5 | success | PASS | True | -0.018213 | -0.018977 | 0.3648 | 1.00 | 10 | False |
| B_haiku_c8_r5 | success | PASS | True | -0.019945 | -0.020520 | 0.7942 | 1.00 | 10 | False |

## Completion (formal failures are outcomes of their arm)

- A: planned 5, attempted 5, completed 5, failed 0, not run 0; completion rate 1.00, failure rate 0.00
- B: planned 5, attempted 5, completed 5, failed 0, not run 0; completion rate 1.00, failure rate 0.00

## Primary (planned numeric comparison): COMPLETE

- all planned runs present and completed (10 of 10 planned runs present)
- A: n 5, median -0.018213, mean -0.017087, min -0.019444, max -0.012362, q1 -0.018818, q3 -0.016598, iqr +0.002220
- B: n 5, median -0.014905, mean -0.015350, min -0.019945, max -0.013005, q1 -0.015395, q3 -0.013498, iqr +0.001897
- effect B−A: median +0.003307, mean +0.001737
- permutation (mean diff): p = 0.3413 over 252 relabellings
- bootstrap 95% CI, median diff: [-0.003033, +0.005813]

## SURVIVOR-CONDITIONED SECONDARY: completed runs only

PUBLIC:
- A: n 5, median -0.018213, mean -0.017087, min -0.019444, max -0.012362, q1 -0.018818, q3 -0.016598, iqr +0.002220
- B: n 5, median -0.014905, mean -0.015350, min -0.019945, max -0.013005, q1 -0.015395, q3 -0.013498, iqr +0.001897
- effect B−A: median +0.003307, mean +0.001737
- permutation (mean diff): p = 0.3413 over 252 relabellings
- bootstrap 95% CI, median diff: [-0.003033, +0.005813]

fresh validation (seed 300):
- A: n 5, median -0.018977, mean -0.017414, min -0.019873, max -0.012220, q1 -0.019111, q3 -0.016887, iqr +0.002224
- B: n 5, median -0.015428, mean -0.015743, min -0.020520, max -0.013074, q1 -0.015812, q3 -0.013881, iqr +0.001931
- effect B−A: median +0.003549, mean +0.001671
- permutation (mean diff): p = 0.4048 over 252 relabellings
- bootstrap 95% CI, median diff: [-0.003591, +0.005992]

## EXPLORATORY: failed runs contribute their last-completed-generation best (re-scored); NOT champions

- not applicable: no formal failure

estimated cost of these runs: $5.9784 (settled cost unknown)
