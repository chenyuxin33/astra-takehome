"""Gradient refinement of a genome's weights: loss, backprop, Adam.

    theta, info = refine(net, X, y, steps=50, lr=0.05, lo=lo, hi=hi)

The loss is binary cross-entropy with logits on a *decision-aligned* logit.
The output node's activation can mutate (sigmoid / tanh / relu), so the
output itself is not a probability. Instead, with z the output node's
pre-activation,

    u = z - THRESHOLD[activation]          # u > 0  <=>  output > 0.5

where THRESHOLD is the pre-activation at which that activation equals 0.5.
Each is strictly increasing where it crosses 0.5, so sign(u) reproduces the
scaffold's `predict()` rule exactly. For a sigmoid output u = z and the loss
is ordinary BCE; for a relu output the loss still has a gradient at z < 0.

Gradients are reverse-mode by hand over `GenomeNetwork.eval_order`; the
forward pass repeats `GenomeNetwork.forward` operation for operation, so it
is bit-identical to the scaffold's (test_q2.py checks both claims, and the
gradient against finite differences).

One charged gradient step = one full-batch Adam update.
"""

from __future__ import annotations

import numpy as np

THRESHOLD = {"sigmoid": 0.0, "tanh": float(np.arctanh(0.5)),
             "relu": 0.5, "identity": 0.5}


def _act(name: str, z: np.ndarray) -> np.ndarray:
    # Same expressions as network._act, so values match bit for bit.
    if name == "sigmoid":
        return 1.0 / (1.0 + np.exp(-np.clip(z, -60, 60)))
    if name == "tanh":
        return np.tanh(z)
    if name == "relu":
        return np.maximum(z, 0.0)
    if name == "identity":
        return z
    raise ValueError(f"unsupported activation {name!r}")


def _dact(name: str, z: np.ndarray, a: np.ndarray) -> np.ndarray:
    if name == "sigmoid":
        return a * (1.0 - a) * (np.abs(z) < 60)   # the forward clips at +-60
    if name == "tanh":
        return 1.0 - a * a
    if name == "relu":
        return (z > 0).astype(float)
    if name == "identity":
        return np.ones_like(z)
    raise ValueError(f"unsupported activation {name!r}")


def _sigmoid(u: np.ndarray) -> np.ndarray:
    return np.exp(-np.logaddexp(0.0, -u))


def _forward(net, theta, X):
    """Pre-activations and values for every node, as GenomeNetwork.forward."""
    k = len(net.weights)
    W, B = theta[:k], theta[k:]
    X = np.atleast_2d(np.asarray(X, dtype=float))
    values = {key: X[:, i] for i, key in enumerate(net.input_keys)}
    zeros = np.zeros(len(X))
    pre = {}
    for node in net.eval_order:
        total = B[net._bias_ix[node]] * np.ones(len(X))
        for ci, src in net._incoming[node]:
            total = total + W[ci] * values.get(src, zeros)
        pre[node] = total
        values[node] = _act(net.activations[net._bias_ix[node]], total)
    return pre, values, zeros


def logits(net, theta, X) -> np.ndarray:
    """Decision-aligned logit u for each row of X (u > 0 <=> output > 0.5)."""
    pre, _, zeros = _forward(net, np.asarray(theta, dtype=float), X)
    out = net.output_keys[0]
    if out not in pre:
        # No path to the output: forward() returns a constant 0, i.e. the
        # identity of 0, whose aligned logit is -0.5. Nothing is trainable.
        return zeros - 0.5
    return pre[out] - THRESHOLD[net.activations[net._bias_ix[out]]]


def output(net, theta, X) -> np.ndarray:
    """Network output, bit-identical to GenomeNetwork.forward."""
    _, values, zeros = _forward(net, np.asarray(theta, dtype=float), X)
    return values.get(net.output_keys[0], zeros)


def loss(net, theta, X, y) -> float:
    u = logits(net, theta, X)
    return float(np.mean(np.logaddexp(0.0, u) - y * u))


def loss_and_grad(net, theta, X, y) -> tuple[float, np.ndarray]:
    theta = np.asarray(theta, dtype=float)
    k = len(net.weights)
    W = theta[:k]
    pre, values, zeros = _forward(net, theta, X)
    n = len(zeros)
    grad = np.zeros_like(theta)
    out = net.output_keys[0]
    if out not in pre:
        u = zeros - 0.5
        return float(np.mean(np.logaddexp(0.0, u) - y * u)), grad
    u = pre[out] - THRESHOLD[net.activations[net._bias_ix[out]]]
    value = float(np.mean(np.logaddexp(0.0, u) - y * u))

    # d loss / d (node value), accumulated from downstream consumers. The
    # loss reads the output's pre-activation directly, so the output enters
    # through d loss / dz, not through its activation.
    d_val: dict[int, np.ndarray] = {}
    for node in reversed(net.eval_order):
        bi = net._bias_ix[node]
        dz = None
        if node in d_val:
            dz = d_val[node] * _dact(net.activations[bi], pre[node], values[node])
        if node == out:
            direct = (_sigmoid(u) - y) / n
            dz = direct if dz is None else dz + direct
        if dz is None:
            continue
        grad[k + bi] = dz.sum()
        for ci, src in net._incoming[node]:
            grad[ci] += (dz * values.get(src, zeros)).sum()
            if src in pre:
                d_val[src] = d_val.get(src, 0.0) + dz * W[ci]
    return value, grad


def param_bounds(net, genome_config) -> tuple[np.ndarray, np.ndarray]:
    """Per-parameter [lo, hi] from the NEAT config's weight and bias limits."""
    k, m = len(net.weights), len(net.biases)
    lo = np.r_[np.full(k, genome_config.weight_min_value),
               np.full(m, genome_config.bias_min_value)]
    hi = np.r_[np.full(k, genome_config.weight_max_value),
               np.full(m, genome_config.bias_max_value)]
    return lo, hi


def refine(net, X, y, steps: int, lr: float, lo, hi,
           beta1: float = 0.9, beta2: float = 0.999, eps: float = 1e-8):
    """Exactly `steps` full-batch Adam updates from the net's current params,
    each followed by projection onto [lo, hi]. Returns (theta, info)."""
    theta = net.get_params().copy()
    m = np.zeros_like(theta)
    v = np.zeros_like(theta)
    projected = 0
    for t in range(1, steps + 1):
        _, g = loss_and_grad(net, theta, X, y)
        m = beta1 * m + (1 - beta1) * g
        v = beta2 * v + (1 - beta2) * g * g
        step = lr * (m / (1 - beta1 ** t)) / (np.sqrt(v / (1 - beta2 ** t)) + eps)
        new = np.clip(theta - step, lo, hi)
        projected += int(np.any(new != theta - step))
        theta = new
    if not np.all(np.isfinite(theta)):
        raise FloatingPointError("refinement produced non-finite parameters")
    return theta, {"projected_steps": projected}
