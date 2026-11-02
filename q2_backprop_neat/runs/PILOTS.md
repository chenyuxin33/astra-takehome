# Q2 pilot runs: what each prefix is

All pilots are exploratory and use validation data only. Held-out data is never read.

| prefix | speciation | status | use |
|---|---|---|---|
| `pilot1_*` (96 runs) | static, compatibility threshold 3.0 | complete; logs under malformed names, see `pilot1_log_index.json`; `evaluations.jsonl` kept on disk only, see `pilot1_evaluations_manifest.json` | preliminary mechanism evidence only. Its lr choice (0.3) is **superseded** because adaptive speciation changes the algorithm |
| `pilot2_*` (60 runs) | static, threshold 3.0, lr 0.3 | 58 ok, 2 crashed in neat-python reproduction (lamarck/spiral/s100 at lam 0 and 0.001: 51 species × 2 > 100) | preliminary mechanism evidence only; no lambda grid was chosen from it |
| `pilot1b_*` | adaptive (band 4–12, ×/÷1.2, T in [0.5, 100]) | not yet run | learning rate, by the pre-registered rule in `pilot_summary.py` |
| `pilot2b_*` | adaptive, at the pilot1b lr | not yet run | lambda grid, by the pre-registered rule in `pilot_summary.py` |

The status files `pilot_lr_failures.txt`, `lr_pilot_status.txt` and `lr_pilot_status_*.txt` record the three pilot 1 runner attempts (see the commit history). Adaptive-pilot status files are named `*_pilot_b_status_*.txt`.
