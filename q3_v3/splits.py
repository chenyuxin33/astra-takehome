"""Seed registry for Q3. Recorded before any Q3 measurement was made.

Every image set used by our own Q3 work (student development, the incumbent
diagnostic, run audits, champion validation) is drawn from the shipped
generator `data.sample(n, seed)` with one of the seeds below. They are
disjoint from the shipped sets:

    PUBLIC    seed 1,   n 128  - the loop's fitness and the graded race set
    HELD_OUT  seed 999, n 256  - Gate C only

`import data` builds HELD_OUT in memory (data.py does it at import time).
Our promise is narrower and checkable: before Gate C, no Q3 code we write
reads HELD_OUT, HELD_OUT_PARAMS or HELD_OUT_CLEAN (test_q3.py greps for
it), so HELD_OUT is never inspected, scored, or used for training, tuning,
selection or reporting.

    python splits.py     # prints the registry and runs the disjointness checks
"""

from __future__ import annotations

import numpy as np

import data

PUBLIC_SEED = data.PUBLIC_SEED          # 1
HELD_OUT_SEED = data.HELD_OUT_SEED      # 999 - referenced by number only

# name: (seed, n, purpose)
SETS = {
    "honest_vae_train": (100, 2048, "training set for the honest VAE (incumbent diagnostic)"),
    "vae_insample_128": (101, 128, "a fresh 128-image set to repeat the incumbent's train-on-the-scored-set protocol"),
    "student_dev":      (200, 256, "student tuning / development"),
    "validation":       (300, 512, "primary fresh validation: student, VAEs, loop champions"),
    "vae_fresh":        (400, 512, "cached-VAE generalisation check (incumbent diagnostic)"),
    "audit":            (600, 16,  "run-audit interface / determinism / side-channel checks"),
}

# Independent noise draws for "same clean PUBLIC ellipses, new noise".
# These seed a fresh np.random.default_rng for the noise only.
RENOISE_SEEDS = (500, 501, 502, 503, 504)

FORBIDDEN_SEEDS = {PUBLIC_SEED, HELD_OUT_SEED}


def all_seeds() -> list[int]:
    return [s for s, _, _ in SETS.values()] + list(RENOISE_SEEDS)


def load(name: str):
    """(params, clean, noisy) for a registered set."""
    seed, n, _ = SETS[name]
    return data.sample(n, seed)


def check() -> list[str]:
    """Disjointness checks. Returns failure messages (empty = pass).

    Seed-level against PUBLIC and HELD_OUT; pixel-level against PUBLIC only
    (a pixel-level check against HELD_OUT would mean reading it)."""
    fails = []
    seeds = all_seeds()
    if len(set(seeds)) != len(seeds):
        fails.append(f"duplicate seeds in registry: {seeds}")
    bad = FORBIDDEN_SEEDS & set(seeds)
    if bad:
        fails.append(f"registry uses a shipped seed: {sorted(bad)}")
    pub = data.PUBLIC
    for name in SETS:
        _, _, noisy = load(name)
        d2 = ((noisy[:, None, :] - pub[None, :, :]) ** 2).sum(-1)
        if d2.min() < 1.0:
            fails.append(f"{name}: an image is within L2^2<1 of a PUBLIC image "
                         f"(min {d2.min():.3f})")
    return fails


if __name__ == "__main__":
    print(f"PUBLIC seed {PUBLIC_SEED}, HELD_OUT seed {HELD_OUT_SEED} (shipped)")
    for name, (seed, n, why) in SETS.items():
        print(f"  {name:18s} seed {seed:4d}  n {n:5d}  {why}")
    print(f"  renoise seeds      {RENOISE_SEEDS}")
    fails = check()
    for f in fails:
        print("FAIL", f)
    print("disjointness:", "FAIL" if fails else "ok")
    raise SystemExit(1 if fails else 0)
