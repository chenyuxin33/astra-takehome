# Gate A analysis: Haiku 4 vs 8 candidates

runs dir `/Users/c.c/Desktop/Papers/ASTRA/astra-takehome/q3_v3/runs`; not yet run: ['A5', 'B5']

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

## Completion (formal failures are outcomes of their arm)

- A: planned 5, attempted 4, completed 4, failed 0, not run 1; completion rate 1.00, failure rate 0.00
- B: planned 5, attempted 4, completed 4, failed 0, not run 1; completion rate 1.00, failure rate 0.00

## Primary (planned numeric comparison): PENDING

- planned runs still missing (interim); no failure so far (8 of 10 planned runs present)

## SURVIVOR-CONDITIONED SECONDARY: completed runs only

PUBLIC:
- A: n 4, median -0.017708, mean -0.016805, min -0.019444, max -0.012362, q1 -0.018974, q3 -0.015539, iqr +0.003435
- B: n 4, median -0.014202, mean -0.014201, min -0.015395, max -0.013005, q1 -0.015028, q3 -0.013375, iqr +0.001653
- effect B−A: median +0.003506, mean +0.002605
- permutation (mean diff): p = 0.1714 over 70 relabellings
- bootstrap 95% CI, median diff: [-0.001840, +0.005879]

fresh validation (seed 300):
- A: n 4, median -0.017999, mean -0.017023, min -0.019873, max -0.012220, q1 -0.019301, q3 -0.015721, iqr +0.003581
- B: n 4, median -0.014654, mean -0.014549, min -0.015812, max -0.013074, q1 -0.015524, q3 -0.013679, iqr +0.001844
- effect B−A: median +0.003345, mean +0.002474
- permutation (mean diff): p = 0.2286 over 70 relabellings
- bootstrap 95% CI, median diff: [-0.002434, +0.006014]

## EXPLORATORY: failed runs contribute their last-completed-generation best (re-scored); NOT champions

- not applicable: no formal failure

estimated cost of these runs: $4.8193 (settled cost unknown)
