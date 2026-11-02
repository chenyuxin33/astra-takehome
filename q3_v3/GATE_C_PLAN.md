# Q3 Gate C: champion selection and the one-shot HELD_OUT evaluation

Written and committed before any Gate C tooling. HELD_OUT has not been
inspected, scored or used. `import data` builds it in memory; that is the only
contact so far.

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
