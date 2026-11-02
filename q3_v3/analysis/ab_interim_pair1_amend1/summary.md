# Gate A analysis: Haiku 4 vs 8 candidates

runs dir `/Users/c.c/Desktop/Papers/ASTRA/astra-takehome/q3_v3/runs`; not yet run: ['A2', 'B2', 'A3', 'B3', 'A4', 'B4', 'A5', 'B5']

| run | status | audit | completed | PUBLIC | validation | est $ | valid rate | last impr. gen | seed champ |
|---|---|---|---|---|---|---|---|---|---|
| A_haiku_c4_r1 | success | PASS | True | -0.018818 | -0.019111 | 0.3719 | 1.00 | 11 | False |
| B_haiku_c8_r1 | success | PASS | True | -0.014905 | -0.015428 | 0.8102 | 1.00 | 10 | False |

## Completion (formal failures are outcomes of their arm)

- A: planned 5, attempted 1, completed 1, failed 0, not run 4; completion rate 1.00, failure rate 0.00
- B: planned 5, attempted 1, completed 1, failed 0, not run 4; completion rate 1.00, failure rate 0.00

## Primary (planned numeric comparison): PENDING

- planned runs still missing (interim); no failure so far (2 of 10 planned runs present)

## SURVIVOR-CONDITIONED SECONDARY: completed runs only

PUBLIC:
- A: n 1, median -0.018818, mean -0.018818, min -0.018818, max -0.018818, q1 -0.018818, q3 -0.018818, iqr +0.000000
- B: n 1, median -0.014905, mean -0.014905, min -0.014905, max -0.014905, q1 -0.014905, q3 -0.014905, iqr +0.000000
- effect B−A: median +0.003913, mean +0.003913
- not computed: needs n >= 2 in both arms

fresh validation (seed 300):
- A: n 1, median -0.019111, mean -0.019111, min -0.019111, max -0.019111, q1 -0.019111, q3 -0.019111, iqr +0.000000
- B: n 1, median -0.015428, mean -0.015428, min -0.015428, max -0.015428, q1 -0.015428, q3 -0.015428, iqr +0.000000
- effect B−A: median +0.003683, mean +0.003683
- not computed: needs n >= 2 in both arms

## EXPLORATORY: failed runs contribute their last-completed-generation best (re-scored); NOT champions

- not applicable: no formal failure

estimated cost of these runs: $1.1821 (settled cost unknown)
