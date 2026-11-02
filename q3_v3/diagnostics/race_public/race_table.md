# Q3 race on PUBLIC (with fresh validation alongside)

Shipped `race.py` (verbatim output: `race_py_stdout.txt`, plots: `race_*.png`) plus the honest VAE, the seed program and the oracle floor, all through `tasks/ellipses.py::evaluate`. Higher is better. Validation = seed 300, n 512. HELD_OUT not used.

| entry | PUBLIC | validation |
|---|---|---|
| vae (k=6) cached incumbent | -0.005051 | -0.034895 |
| student (yours) | -0.009607 | -0.009805 |
| oracle: true clean render (floor, reference) | -0.009833 | -0.010049 |
| champion (A_haiku_c4_r3)  <- SELECTED | -0.012362 | -0.012220 |
| champion (B_haiku_c8_r3) | -0.013005 | -0.013074 |
| champion (B_haiku_c8_r4) | -0.013498 | -0.013881 |
| vae k=6 honest (seed-100 training set) | -0.014475 | -0.014322 |
| champion (B_haiku_c8_r1) | -0.014905 | -0.015428 |
| champion (B_haiku_c8_r2) | -0.015395 | -0.015812 |
| champion (A_haiku_c4_r2) | -0.016598 | -0.016887 |
| pca (k=6) | -0.017312 | -0.019519 |
| champion (A_haiku_c4_r5) | -0.018213 | -0.018977 |
| champion (A_haiku_c4_r1) | -0.018818 | -0.019111 |
| champion (A_haiku_c4_r4) | -0.019444 | -0.019873 |
| champion (B_haiku_c8_r5) | -0.019945 | -0.020520 |
| seed program | -0.027190 | -0.027523 |
| mean | -0.045404 | -0.044252 |

race.py's printed table matched the recorded full-precision scores for all 14 of its entries (to its 4-decimal print).
The cached VAE's PUBLIC score is in-sample (see diagnostics/INCUMBENT_VERDICT.md); mean and PCA are also fit on PUBLIC.
