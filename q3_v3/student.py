"""YOUR model. This is the piece you implement.

Write an `encode`/`decode` pair, in whatever style you like — a
hand-designed estimator, a fitted model, something trained with `vae.py`,
anything — and race it against the loop and the baselines with `race.py`.
It is scored by exactly the same evaluator as every loop candidate
(`tasks/ellipses.py::evaluate`), under the same rules:

  - encode(img) sees ONLY the 256 floats of one image (plus any fixed
    constants or precomputed model weights you build in). It returns
    exactly 6 finite numbers.
  - decode(z) sees ONLY those 6 numbers. The latent is the only channel
    between the two functions.
  - Deterministic. No looking up the answer: the model must work because
    it measures the image, not because it recognises it.

Unlike loop candidates you are not limited to the standard library —
numpy, `data.render`, and models you train yourself are all fair game, as
long as the two rules above hold.

Our model: inverse graphics. The latent IS the generator's parameter vector
(cx, cy, a, b, theta, A). encode estimates it from the one image it is given
- a moment-based initialiser, then a bounded, fixed-iteration Levenberg-
Marquardt fit of `data.render(p)` to the image (maximum likelihood under the
generator's Gaussian pixel noise). decode renders it. No weights, no training
data, no per-image state; see STUDENT_PROTOCOL.md and test_student.py.
"""

from __future__ import annotations

import math

import numpy as np

from data import render

# Bounds on the latent. Loose relative to the generator's documented ranges
# (cx, cy in 5..11; a in 2.2..4.4; b in 1.4..a; A in 0.6..1.0) so the fit is
# not pinned to them. b <= a is enforced as well.
LO = (-1.0, -1.0, 0.7, 0.7, -math.inf, 0.0)
HI = (16.0, 16.0, 8.0, 8.0, math.inf, 2.0)
DEFAULT = (7.5, 7.5, 2.5, 2.0, 0.0, 0.8)    # used only if the image has no bright pixels

THRESH = 0.3        # moment initialiser: pixels above this are "inside"
ITERS = 40          # LM iterations (fixed upper bound)
FD_STEP = 1e-4      # central finite-difference step
LAM0 = 1e-2         # initial LM damping

_JJ, _II = np.meshgrid(np.arange(16.0), np.arange(16.0))     # column, row
_JJ, _II = _JJ.ravel(), _II.ravel()


def _project(p: np.ndarray) -> np.ndarray:
    p = np.clip(p, LO, HI)
    if p[3] > p[2]:
        p[3] = p[2]
    return p


def _canonical(p: np.ndarray) -> list[float]:
    p = _project(p.copy())
    p[4] = math.fmod(p[4], math.pi)
    if p[4] < 0.0:
        p[4] += math.pi
    return [float(v) for v in p]


def _init(x: np.ndarray) -> np.ndarray:
    """Thresholded intensity moments: centroid, principal axes, interior level."""
    w = np.where(x > THRESH, x, 0.0)
    m = w.sum()
    if m <= 0.0:
        return np.array(DEFAULT, dtype=float)
    cx = float((w * _JJ).sum() / m)
    cy = float((w * _II).sum() / m)
    dx, dy = _JJ - cx, _II - cy
    sxx = (w * dx * dx).sum() / m
    syy = (w * dy * dy).sum() / m
    sxy = (w * dx * dy).sum() / m
    tr, det = sxx + syy, sxx * syy - sxy * sxy
    disc = math.sqrt(max(tr * tr / 4.0 - det, 0.0))
    l1, l2 = tr / 2.0 + disc, max(tr / 2.0 - disc, 1e-6)
    theta = 0.5 * math.atan2(2.0 * sxy, sxx - syy)          # major-axis angle
    a, b = 2.0 * math.sqrt(l1), 2.0 * math.sqrt(l2)          # uniform ellipse: var = r^2/4
    u = dx * math.cos(theta) + dy * math.sin(theta)
    v = -dx * math.sin(theta) + dy * math.cos(theta)
    inside = (u / a) ** 2 + (v / b) ** 2 < 0.36
    amp = float(x[inside].mean()) if inside.any() else float(w[w > 0].mean())
    return _project(np.array([cx, cy, a, b, theta, amp], dtype=float))


def _fit(x: np.ndarray, p: np.ndarray) -> np.ndarray:
    """Bounded Levenberg-Marquardt on sum((render(p) - x)^2), at most ITERS steps."""
    eye = np.eye(6)
    r = render(p)[0] - x
    cost = float(r @ r)
    lam = LAM0
    for _ in range(ITERS):
        probes = np.concatenate([p + FD_STEP * eye, p - FD_STEP * eye])
        R = render(probes)
        J = ((R[:6] - R[6:]) / (2.0 * FD_STEP)).T                 # (256, 6)
        g = J.T @ r
        H = J.T @ J
        prev = cost
        for _ in range(8):
            step = np.linalg.solve(H + lam * np.diag(np.diag(H) + 1e-9), -g)
            q = _project(p + step)
            rq = render(q)[0] - x
            cq = float(rq @ rq)
            if cq < cost:
                p, r, cost, lam = q, rq, cq, max(lam / 3.0, 1e-7)
                break
            lam *= 4.0
        if prev - cost <= 1e-10 * prev:          # no (meaningful) improvement
            break
    return p


START_OFFSETS = (0.0, math.pi / 2, math.pi / 4, -math.pi / 4)   # theta offsets


def _sse(x: np.ndarray, p: np.ndarray) -> float:
    r = render(p)[0] - x
    return float(r @ r)


def encode(img):
    """img: list of 256 floats. Return a list of exactly 6 numbers.

    Multi-start (V2): from a fit that collapses onto the b = a boundary the
    orientation has no gradient, so the fit is restarted from the moment
    estimate with theta rotated by each offset; the lowest-error fit to this
    image wins (earliest start on ties)."""
    x = np.asarray(img, dtype=float).reshape(256)
    p0 = _init(x)
    best, best_cost = None, math.inf
    for off in START_OFFSETS:
        s = p0.copy()
        s[4] += off
        p = _fit(x, s)
        c = _sse(x, p)
        if c < best_cost:
            best, best_cost = p, c
    return _canonical(best)


def encode_single(img):
    """Variant V1 (one start), kept for the ablation in student_eval.py."""
    x = np.asarray(img, dtype=float).reshape(256)
    return _canonical(_fit(x, _init(x)))


def encode_moments(img):
    """Variant V0 (initialiser only), kept for the ablation in student_eval.py."""
    x = np.asarray(img, dtype=float).reshape(256)
    return _canonical(_init(x))


def decode(z):
    """z: the 6-number list produced by encode. Return 256 floats."""
    p = np.asarray([float(v) for v in z], dtype=float)
    if p.shape != (6,) or not np.all(np.isfinite(p)) or p[2] <= 0.0 or p[3] <= 0.0:
        raise ValueError(f"latent must be 6 finite numbers with positive axes, got {z!r}")
    return [float(v) for v in render(p)[0]]


def fns():
    """The (encode, decode) pair race.py and the evaluator consume."""
    return encode, decode
