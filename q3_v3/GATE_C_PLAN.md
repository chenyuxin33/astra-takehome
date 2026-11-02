# Q3 Gate C: champion selection and the one-shot HELD_OUT evaluation

Written and committed before any Gate C tooling (`f0b64f0`). **The one-shot
evaluation has now run, exactly once (`326e3ac`).** The results are below and
in `heldout/`.

## Selected loop champion (approved by the user)

**Rule.** Among the 10 formal Gate A runs (`A_haiku_c4_r1…r5`,
`B_haiku_c8_r1…r5`), the selected champion is the one with the best
fresh-validation score: validation set seed 300, n = 512, scored by the
shipped evaluator in `analysis/ab_final/results.json`. Ties go to the earlier
run.

**Excluded from the pool:**
- the mock run, whose scores mean nothing;
- the smoke runs, whose champions are the seed program.

**Selected: `A_haiku_c4_r3`.** Validation −0.012220, PUBLIC −0.012362. The
runner-up is `B_haiku_c8_r3` (validation −0.013074). It is best on PUBLIC
as well, so the choice does not depend on which set the rule uses.

**Disclosure.** The rule was fixed after the validation scores were visible.
No HELD_OUT information existed then. Using validation for selection is the
rule CLAUDE.md prescribes.

**Frozen.** The champion is not changed after HELD_OUT is seen, and the
method is not tuned.

## What the one-shot evaluation scores (all frozen and hashed in `heldout_manifest.json`)

| entry | source |
|---|---|
| student (frozen at `bdbe031`) | `student.py` |
| mean baseline | `baselines.mean_fns()` (fit on PUBLIC) |
| PCA k=6 | `baselines.pca_fns()` (fit on PUBLIC) |
| cached VAE (incumbent) | `baseline_cache/vae_k6.npz` |
| honest VAE (trained on seed 100) | `frozen/honest_vae_k6_seed100.npz`, saved once and hashed |
| seed program | `tasks/ellipses.py::SEED` |
| all 10 formal champions | `runs/<id>/best.py`; the selected one is marked |
| oracle (clean render) | `data.HELD_OUT_CLEAN` against `data.HELD_OUT`: the noise floor, for the incumbent verdict only |

**Metric.** The shipped `ellipses.evaluate(fns, images=data.HELD_OUT)`.

**Independent check.** A per-image recomputation must agree to within 1e-12.

**Reported per entry.** The score, and a 95% interval over the 256 images
(mean ± 1.96 × the standard error of the per-image score).

**Arm A vs arm B on HELD_OUT: DESCRIPTIVE ONLY.** It reports medians, means
and B − A, as a transfer check. It does not change the Gate A verdict,
which is final on PUBLIC.

## One-shot rules

- **`evaluate_heldout.py` refuses to run if:**
  - `heldout/heldout_results.json` exists;
  - any file hash differs from the manifest (entries and evaluation code);
  - the manifest was built from a dirty tree;
  - the tree has changes other than untracked output;
  - `OPENROUTER_API_KEY` is set.
- **It runs exactly once.** A rerun is allowed only for a documented
  infrastructure failure that revealed no outcome.
- **After it runs,** nothing is re-selected, retuned or rerun for a better
  number.
- **Cost:** none. It makes no API calls.

## Result of the one-shot evaluation (run once; nothing re-selected or rerun)

**How it ran.**
- Command: `cd q3_v3 && env -u OPENROUTER_API_KEY ../.venv/bin/python
  evaluate_heldout.py`, at `d2ee1d5`, against manifest `9460ad7`
  (sha256 `3617d462…`).
- Exit 0, status ok. HELD_OUT is seed 999, n = 256.
- The evaluator and the independent per-image recomputation agree to within
  2.2e-16 for all 16 entries.

| entry | HELD_OUT | 95% interval | validation | PUBLIC |
|---|---|---|---|---|
| student | **−0.009691** | [−0.009790, −0.009592] | −0.009805 | −0.009607 |
| oracle floor (clean render) | −0.009933 | | −0.010049 | −0.009833 |
| **A_haiku_c4_r3 (selected)** | **−0.011648** | [−0.012034, −0.011261] | −0.012220 | −0.012362 |
| B_haiku_c8_r3 | −0.012528 | [−0.012944, −0.012111] | −0.013074 | −0.013005 |
| honest VAE | −0.014221 | [−0.014545, −0.013896] | −0.014322 | −0.014475 |
| PCA k=6 | −0.019535 | [−0.020240, −0.018829] | −0.019519 | −0.017312 |
| seed program | −0.027453 | [−0.029478, −0.025428] | −0.027523 | −0.027190 |
| cached VAE (incumbent) | −0.034619 | [−0.036016, −0.033222] | −0.034895 | −0.005051 |
| mean | −0.044415 | [−0.046601, −0.042230] | −0.044252 | −0.045404 |

The other 8 champions run from −0.013620 to −0.020423. All 16 entries are in
`heldout/heldout_report.md`.

- **The student** scores above the held-out oracle floor, as it did on
  validation and PUBLIC. Its fit absorbs about 6/256 of the noise.
- **The selected champion** is the best of the 10 loop champions on
  HELD_OUT, as it was on validation. The champions' HELD_OUT ranking is
  identical to their validation ranking (Spearman 1.0).
- **The cached VAE** scores −0.0346 on HELD_OUT against −0.0051 on PUBLIC.
  This matches the fresh-image diagnostic (−0.0346 / −0.0349) and confirms
  that the incumbent's PUBLIC number is in-sample.
- **Arm A vs B on HELD_OUT, DESCRIPTIVE ONLY:**
  - medians: A −0.018606, B −0.014989;
  - B − A: median +0.003618, mean +0.001739.

  These match PUBLIC and validation. The Gate A verdict, not distinguishable
  at n = 5, stays final on PUBLIC.
