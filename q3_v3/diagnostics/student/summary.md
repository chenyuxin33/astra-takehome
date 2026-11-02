# Student evaluation

commit `bdbe0310b0f4c77ec4dce7ebc7899f12b2065365`, student.py sha256 `3f4115e6c86d0eaf…`, validation seed 300 (n 512). Scores: shipped evaluator, higher is better.

Oracle (true clean image) on validation: -0.010049

| model | validation (fresh) | PUBLIC | s / 512 val images |
|---|---|---|---|
| student V2 (frozen) | -0.009805 | -0.009607 | 1.97 |
| student V1 single-start | -0.009814 | -0.009634 | 0.30 |
| student V0 moments only | -0.011773 | -0.012343 | 0.03 |
| mean (fit on PUBLIC) | -0.044252 | -0.045404 | 0.01 |
| pca k=6 (fit on PUBLIC) | -0.019519 | -0.017312 | 0.02 |
| vae k=6 cached (trained on PUBLIC) | -0.034895 | -0.005051 | 0.02 |
| vae k=6 honest (trained on seed 100) | -0.014322 | -0.014475 | 0.02 |

## Where the student's error comes from (validation)

- independent recomputation of the score: -0.009805
- score = −(noise 0.010049 + model error vs clean 0.000251 − fitted noise 0.000495)
- per-image error vs clean, p50/p90/p99/max: 0.000229 / 0.000442 / 0.000733 / 0.000934

- by_minor_axis: b [1.4, 1.8) n=127 0.000265; b [1.8, 2.2) n=129 0.000258; b [2.2, 2.8) n=139 0.000233; b [2.8, 4.5) n=117 0.000249
- by_elongation: a/b [1, 1.1) n=88 0.000235; a/b [1.1, 1.3) n=129 0.000264; a/b [1.3, 1.7) n=172 0.000236; a/b [1.7, 4) n=123 0.000270
- by_amplitude: A [0.6, 0.7) n=130 0.000257; A [0.7, 0.8) n=132 0.000248; A [0.8, 0.9) n=119 0.000241; A [0.9, 1.01) n=131 0.000257
- by_edge_margin: margin [-5, 0) n=3 0.000220; margin [0, 1) n=61 0.000242; margin [1, 2) n=144 0.000260; margin [2, 3) n=192 0.000238; margin [3, 10) n=112 0.000266

| parameter | median abs error | p90 abs error |
|---|---|---|
| cx | 0.0348 | 0.0875 |
| cy | 0.0329 | 0.0892 |
| a | 0.0507 | 0.1377 |
| b | 0.0384 | 0.0971 |
| theta (a/b >= 1.2) | 0.0276 | 0.0932 |
| A | 0.0181 | 0.0470 |

worst 5 (true vs estimated cx, cy, a, b, theta, A):
- #116 err 0.00093: true [9.894, 10.386, 2.867, 2.527, 2.658, 0.942] est [9.818, 10.473, 2.823, 2.475, 3.062, 0.926]
- #399 err 0.00084: true [6.773, 7.244, 3.59, 3.59, 1.442, 0.718] est [6.716, 7.339, 3.78, 3.54, 2.022, 0.722]
- #217 err 0.00081: true [7.734, 6.51, 2.804, 2.59, 1.56, 0.948] est [7.664, 6.593, 2.737, 2.715, 0.162, 0.928]
- #325 err 0.00079: true [5.79, 7.952, 3.352, 2.981, 0.605, 0.882] est [5.814, 7.921, 3.418, 2.943, 0.541, 0.801]
- #427 err 0.00076: true [9.659, 9.147, 2.231, 1.62, 2.792, 0.907] est [9.705, 9.287, 2.382, 1.611, 2.747, 0.913]
