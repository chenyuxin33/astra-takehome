# student.py development protocol (written before implementation)

**Method.** Inverse graphics.
- `encode` estimates (cx, cy, a, b, θ, A) from the one noisy image:
  1. a deterministic initialiser from thresholded intensity moments (centroid,
     second-moment eigen-decomposition, interior mean);
  2. a bounded, fixed-iteration Levenberg–Marquardt refinement of the
     sum-of-squares error between `data.render(p)` and the image, using a
     central finite-difference Jacobian;
  3. explicit bounds, b ≤ a, and θ canonicalised to [0, π).
- `decode` is `data.render(z)` after validating that z has 6 finite values and
  positive axes.

**Variants.** At most two are compared:
- V0: the moment initialiser alone;
- V1: V0 plus LM refinement.

A third variant is added only if V1 shows a specific failure on the
development set, and is recorded here before it is scored.

**Data (from `splits.py`).**

| set | seed | n | role |
|---|---|---|---|
| `student_dev` | 200 | 256 | debugging and choosing between variants |
| `validation` | 300 | 512 | primary reported metric; choosing between variants when dev is ambiguous |
| PUBLIC | 1 | 128 | scored once, after the method is frozen and validation is recorded; no tuning on it |

The student never imports or reads PUBLIC, PUBLIC_PARAMS, PUBLIC_CLEAN or
anything from HELD_OUT. It imports only `numpy`, `math` and
`from data import render`.

**Tests (`test_student.py`).**
- determinism across repeated calls;
- the same outputs in reverse order;
- encode and decode agree when run in separate fresh processes;
- the shipped evaluator rejects bad latents (wrong size, NaN);
- `decode` raises on a malformed z;
- the student passes `audit_run.static_scan` with its allowlist;
- runtime is measured over the validation set.

**Reported.** Scores on validation and PUBLIC for the student, mean, PCA, the
cached VAE and the honest VAE; runtime; and a breakdown of the residual error
against the true parameters on validation.
