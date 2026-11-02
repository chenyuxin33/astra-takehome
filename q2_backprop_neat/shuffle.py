"""Shuffled Lamarckian write-back: the A2 alignment control.

    theta_inh, info = shuffled_writeback(theta_used, k, key=(run_seed, generation, genome_id))

`theta_used` is a refined genome's parameter vector as GenomeNetwork lays it
out: k enabled-connection weights, then the biases of the nodes in
eval_order (hidden and output). The genome is scored on theta_used as
usual; only what is written back into its genes is shuffled:

    theta_inh[:k] = theta_used[:k][perm_weights]
    theta_inh[k:] = theta_used[k:][perm_biases]

Each permutation is a uniformly drawn derangement of its group (rejection
sampling: redraw until no position keeps its own value's index), so the
parameter multiset of each group is preserved, nothing moves between
weights and biases, and no position keeps its index when the group has at
least two entries. A group of size 0 or 1 is left as it is (logged as
trivial). Response and time constant are not in theta (they are fixed at
1.0 by the config and unused by the forward pass) and are never touched.

The generator is numpy's, seeded with
SeedSequence([SHUFFLE_TAG, run_seed, generation, genome_id]); Python's
`random`, which neat-python uses, and numpy's global state are never read
or advanced.
"""

from __future__ import annotations

import numpy as np

SHUFFLE_TAG = 0x53485546          # "SHUF": keeps this stream apart from speciation's
MAX_DRAWS = 10_000


class ShuffleFailure(RuntimeError):
    pass


def shuffle_rng(run_seed: int, generation: int, genome_id: int) -> np.random.Generator:
    return np.random.default_rng(np.random.SeedSequence(
        [SHUFFLE_TAG, int(run_seed), int(generation), int(genome_id)]))


def derangement(n: int, rng: np.random.Generator) -> np.ndarray:
    """A uniformly random permutation of range(n) with no fixed point
    (identity for n < 2)."""
    ident = np.arange(n)
    if n < 2:
        return ident
    for _ in range(MAX_DRAWS):
        p = rng.permutation(n)
        if np.all(p != ident):
            return p
    raise ShuffleFailure(f"no derangement of {n} found in {MAX_DRAWS} draws")


def shuffled_writeback(theta_used, k: int, key) -> tuple[np.ndarray, dict]:
    """The parameters to write back for a refined genome, and the record of
    the shuffle. key = (run_seed, generation, genome_id)."""
    theta = np.asarray(theta_used, dtype=float)
    m = len(theta) - k
    if not 0 <= k <= len(theta):
        raise ShuffleFailure(f"{k} weights in a vector of {len(theta)} parameters")
    rng = shuffle_rng(*key)
    pw = derangement(k, rng)
    pb = derangement(m, rng)
    inh = np.concatenate([theta[:k][pw], theta[k:][pb]])
    info = {
        "seed_entropy": [SHUFFLE_TAG, *map(int, key)],
        "n_weights": k, "n_biases": m,
        "perm_weights": pw.tolist(), "perm_biases": pb.tolist(),
        "nontrivial": bool(k >= 2 or m >= 2),
        "positions_moved": int(np.sum(pw != np.arange(k)) + np.sum(pb != np.arange(m))),
        "values_changed": int(np.sum(inh != theta)),
    }
    return inh, info


def shuffle_violation(theta_used, theta_inh, info) -> str | None:
    """Why (theta_used -> theta_inh, info) is not a valid shuffled write-back,
    or None. Rechecks from the recorded permutations alone."""
    theta, inh = np.asarray(theta_used, dtype=float), np.asarray(theta_inh, dtype=float)
    k, m = info["n_weights"], info["n_biases"]
    pw, pb = np.array(info["perm_weights"], dtype=int), np.array(info["perm_biases"], dtype=int)
    if k + m != len(theta) or inh.shape != theta.shape:
        return f"group sizes {k}+{m} do not match {len(theta)} parameters"
    for name, p, n in (("weight", pw, k), ("bias", pb, m)):
        if sorted(p.tolist()) != list(range(n)):
            return f"{name} permutation is not a permutation of its group"
        if n >= 2 and np.any(p == np.arange(n)):
            return f"{name} permutation has a fixed point"
        if n < 2 and p.tolist() != list(range(n)):
            return f"{name} group of size {n} was not left as it is"
    if not (np.array_equal(inh[:k], theta[:k][pw]) and np.array_equal(inh[k:], theta[k:][pb])):
        return "written parameters != the refined parameters under the recorded permutations"
    if not (np.array_equal(np.sort(inh[:k]), np.sort(theta[:k]))
            and np.array_equal(np.sort(inh[k:]), np.sort(theta[k:]))):
        return "a group's parameter multiset changed"
    return None
