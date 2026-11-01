"""Fit / validation split carved out of the frozen train split.

    from splits import fit_val
    X_fit, y_fit, X_val, y_val = fit_val("spiral")

The held-out split from `datasets.get_dataset` is dropped here and never
returned: training, refinement and champion selection only ever see fit and
validation points. Held-out accuracy is read once, by `evaluate_heldout.py`.

The validation set is a fixed, seeded, stratified 20% of the train split.
The frozen train / held-out splits themselves are not regenerated.
"""

from __future__ import annotations

import hashlib

import numpy as np

from datasets import get_dataset

VAL_FRACTION = 0.2
VAL_SEED = 20261101


def split_indices(name: str) -> tuple[np.ndarray, np.ndarray]:
    """(fit_idx, val_idx): sorted, disjoint indices into the train split."""
    _, y, _, _ = get_dataset(name)
    rng = np.random.default_rng(VAL_SEED + sum(map(ord, name)))
    val = []
    for label in (0.0, 1.0):
        idx = np.flatnonzero(y == label)
        val.append(rng.permutation(idx)[:int(round(VAL_FRACTION * len(idx)))])
    val_idx = np.sort(np.concatenate(val))
    fit_idx = np.setdiff1d(np.arange(len(y)), val_idx)
    return fit_idx, val_idx


def fit_val(name: str):
    """Return (X_fit, y_fit, X_val, y_val) for one of the datasets."""
    X, y, _, _ = get_dataset(name)
    fit_idx, val_idx = split_indices(name)
    return X[fit_idx], y[fit_idx], X[val_idx], y[val_idx]


def sha256_array(a: np.ndarray) -> str:
    return hashlib.sha256(np.ascontiguousarray(a, dtype=float).tobytes()).hexdigest()


def split_info(name: str) -> dict:
    """Indices and data hashes, saved with every run."""
    fit_idx, val_idx = split_indices(name)
    X_fit, y_fit, X_val, y_val = fit_val(name)
    return {
        "dataset": name, "val_fraction": VAL_FRACTION, "val_seed": VAL_SEED,
        "fit_idx": fit_idx.tolist(), "val_idx": val_idx.tolist(),
        "sha256": {"X_fit": sha256_array(X_fit), "y_fit": sha256_array(y_fit),
                   "X_val": sha256_array(X_val), "y_val": sha256_array(y_val)},
    }
