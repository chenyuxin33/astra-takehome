# Gate C one-shot evaluation on HELD_OUT (n = 256)

manifest built at `e7a435fdb8cfd6300fb65a3d3d19fea5fac76e1b`; selected champion **A_haiku_c4_r3** (validation -0.012220). Higher is better. 95% interval over images.

| entry | score | 95% interval | PUBLIC (recorded) | validation (recorded) |
|---|---|---|---|---|
| student | -0.009691 | [-0.009790, -0.009592] | – | – |
| A_haiku_c4_r3  <- SELECTED | -0.011648 | [-0.012034, -0.011261] | -0.012362 | -0.012220 |
| B_haiku_c8_r3 | -0.012528 | [-0.012944, -0.012111] | -0.013005 | -0.013074 |
| B_haiku_c8_r4 | -0.013620 | [-0.014251, -0.012990] | -0.013498 | -0.013881 |
| vae_honest_seed100 | -0.014221 | [-0.014545, -0.013896] | – | – |
| B_haiku_c8_r1 | -0.014989 | [-0.015616, -0.014362] | -0.014905 | -0.015428 |
| B_haiku_c8_r2 | -0.015460 | [-0.016077, -0.014842] | -0.015395 | -0.015812 |
| A_haiku_c4_r2 | -0.016659 | [-0.017324, -0.015993] | -0.016598 | -0.016887 |
| A_haiku_c4_r5 | -0.018606 | [-0.019362, -0.017851] | -0.018213 | -0.018977 |
| A_haiku_c4_r1 | -0.019012 | [-0.019872, -0.018153] | -0.018818 | -0.019111 |
| pca_k6 | -0.019535 | [-0.020240, -0.018829] | – | – |
| A_haiku_c4_r4 | -0.019791 | [-0.020622, -0.018961] | -0.019444 | -0.019873 |
| B_haiku_c8_r5 | -0.020423 | [-0.021383, -0.019464] | -0.019945 | -0.020520 |
| seed_program | -0.027453 | [-0.029478, -0.025428] | – | – |
| vae_cached_incumbent | -0.034619 | [-0.036016, -0.033222] | – | – |
| mean | -0.044415 | [-0.046601, -0.042230] | – | – |

Oracle floor (clean render): -0.009933

## Arm A vs B on HELD_OUT: DESCRIPTIVE ONLY - transfer check; the Gate A verdict is final on PUBLIC

- A: median -0.018606, mean -0.017143, range [-0.019791, -0.011648], IQR 0.002354
- B: median -0.014989, mean -0.015404, range [-0.020423, -0.012528], IQR 0.001839
- B−A: median +0.003618, mean +0.001739

Independent per-image recomputation agrees for all entries: True
