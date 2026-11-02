"""Score the frozen student and the references on fresh validation, then PUBLIC.

    python student_eval.py [--out diagnostics/student]

Order is part of the protocol (STUDENT_PROTOCOL.md): validation.json is
written before PUBLIC is scored. Scores come from the shipped evaluator
(tasks/ellipses.py::evaluate); the student's are also recomputed
independently with numpy. HELD_OUT is not touched.

Residual analysis (validation only, where the true parameters are our own
fresh draws): score = -[ mean (R-C)^2  - 2 mean (R-C)N  + mean N^2 ]
with R the reconstruction, C the clean render, N the pixel noise.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import baselines  # noqa: E402
import data  # noqa: E402
import splits  # noqa: E402
import student  # noqa: E402
from tasks import ellipses  # noqa: E402
from vae import VAE  # noqa: E402


def honest_vae():
    """The incumbent's config trained on fresh images only (as in incumbent_diagnostic.py)."""
    _, _, X = splits.load("honest_vae_train")
    m = VAE(ambient=data.AMBIENT, hidden=baselines.VAE_HIDDEN, latent=data.LATENT,
            beta=baselines.VAE_BETA, seed=baselines.VAE_SEED)
    m.train(X, epochs=4000)
    return baselines.vae_fns(m)


def entries():
    return [
        ("student V2 (frozen)", student.fns()),
        ("student V1 single-start", (student.encode_single, student.decode)),
        ("student V0 moments only", (student.encode_moments, student.decode)),
        ("mean (fit on PUBLIC)", baselines.mean_fns()),
        ("pca k=6 (fit on PUBLIC)", baselines.pca_fns()),
        ("vae k=6 cached (trained on PUBLIC)", baselines.vae_fns()),
        ("vae k=6 honest (trained on seed 100)", honest_vae()),
    ]


def score_all(ents, images):
    rows = {}
    for name, fns in ents:
        t = time.perf_counter()
        s = ellipses.evaluate(fns, images=images)
        rows[name] = {"score": s, "seconds": time.perf_counter() - t}
    return rows


def residuals(P, C, X):
    Z = np.array([student.encode(list(x)) for x in X])
    R = np.array([student.decode(list(z)) for z in Z])
    N = X - C
    e = ((R - C) ** 2).mean(1)
    terms = {"mean_noise_sq": float((N ** 2).mean()), "model_err_vs_clean": float(e.mean()),
             "fitted_noise_2cov": float(2 * ((R - C) * N).mean()),
             "independent_score": float(-((R - X) ** 2).mean())}
    a, b, A = P[:, 2], P[:, 3], P[:, 5]
    edge = np.minimum.reduce([P[:, 0] - a, 15 - P[:, 0] - a, P[:, 1] - a, 15 - P[:, 1] - a])

    def bins(v, label, edges):
        out = []
        for lo, hi in zip(edges[:-1], edges[1:]):
            m = (v >= lo) & (v < hi)
            if m.any():
                out.append({"bin": f"{label} [{lo:g}, {hi:g})", "n": int(m.sum()),
                            "mean_err_vs_clean": float(e[m].mean())})
        return out

    dth = np.abs(((Z[:, 4] - P[:, 4]) + math.pi / 2) % math.pi - math.pi / 2)
    elong = a / b >= 1.2
    perr = {}
    for i, n in enumerate(data.PARAM_NAMES):
        if n == "theta":
            d = dth[elong]
            perr["theta (a/b >= 1.2)"] = {"median_abs": float(np.median(d)),
                                          "p90_abs": float(np.percentile(d, 90))}
        else:
            d = np.abs(Z[:, i] - P[:, i])
            perr[n] = {"median_abs": float(np.median(d)), "p90_abs": float(np.percentile(d, 90))}
    worst = [{"index": int(i), "err_vs_clean": float(e[i]),
              "true": [round(float(v), 3) for v in P[i]],
              "est": [round(float(v), 3) for v in Z[i]]} for i in np.argsort(-e)[:5]]
    return {"terms": terms, "per_image_err_percentiles": {
                q: float(np.percentile(e, q)) for q in (50, 90, 99, 100)},
            "by_minor_axis": bins(b, "b", [1.4, 1.8, 2.2, 2.8, 4.5]),
            "by_elongation": bins(a / b, "a/b", [1.0, 1.1, 1.3, 1.7, 4.0]),
            "by_amplitude": bins(A, "A", [0.6, 0.7, 0.8, 0.9, 1.01]),
            "by_edge_margin": bins(edge, "margin", [-5, 0, 1, 2, 3, 10]),
            "param_abs_error": perr, "worst5": worst}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(HERE / "diagnostics" / "student"))
    out = Path(ap.parse_args().out)
    if out.exists():
        raise SystemExit(f"refusing to overwrite {out}")
    out.mkdir(parents=True)
    meta = {"commit": subprocess.run(["git", "rev-parse", "HEAD"], cwd=HERE, capture_output=True,
                                     text=True).stdout.strip(),
            "dirty": subprocess.run(["git", "status", "--porcelain"], cwd=HERE, capture_output=True,
                                    text=True).stdout.splitlines(),
            "student_sha256": hashlib.sha256((HERE / "student.py").read_bytes()).hexdigest(),
            "validation": splits.SETS["validation"][:2]}
    ents = entries()

    Pv, Cv, Xv = splits.load("validation")
    val = {"meta": meta, "oracle_score": float(-((Cv - Xv) ** 2).mean()),
           "scores": score_all(ents, Xv), "residuals": residuals(Pv, Cv, Xv)}
    (out / "validation.json").write_text(json.dumps(val, indent=1) + "\n")   # before PUBLIC

    pub = {"meta": meta, "scores": score_all(ents, data.PUBLIC)}
    (out / "public.json").write_text(json.dumps(pub, indent=1) + "\n")
    (out / "summary.md").write_text(summary(val, pub))
    print(summary(val, pub))
    return 0


def summary(val, pub) -> str:
    L = ["# Student evaluation", "",
         f"commit `{val['meta']['commit']}`, student.py sha256 `{val['meta']['student_sha256'][:16]}…`, "
         f"validation seed {val['meta']['validation'][0]} (n {val['meta']['validation'][1]}). "
         "Scores: shipped evaluator, higher is better.", "",
         f"Oracle (true clean image) on validation: {val['oracle_score']:+.6f}", "",
         "| model | validation (fresh) | PUBLIC | s / 512 val images |", "|---|---|---|---|"]
    for k in val["scores"]:
        L.append(f"| {k} | {val['scores'][k]['score']:+.6f} | {pub['scores'][k]['score']:+.6f} | "
                 f"{val['scores'][k]['seconds']:.2f} |")
    r = val["residuals"]
    t = r["terms"]
    L += ["", "## Where the student's error comes from (validation)", "",
          f"- independent recomputation of the score: {t['independent_score']:+.6f}",
          f"- score = −(noise {t['mean_noise_sq']:.6f} + model error vs clean "
          f"{t['model_err_vs_clean']:.6f} − fitted noise {t['fitted_noise_2cov']:.6f})",
          "- per-image error vs clean, p50/p90/p99/max: " + " / ".join(
              f"{v:.6f}" for v in r["per_image_err_percentiles"].values()), ""]
    for key in ("by_minor_axis", "by_elongation", "by_amplitude", "by_edge_margin"):
        L.append(f"- {key}: " + "; ".join(f"{b['bin']} n={b['n']} {b['mean_err_vs_clean']:.6f}"
                                          for b in r[key]))
    L += ["", "| parameter | median abs error | p90 abs error |", "|---|---|---|"]
    for k, v in r["param_abs_error"].items():
        L.append(f"| {k} | {v['median_abs']:.4f} | {v['p90_abs']:.4f} |")
    L += ["", "worst 5 (true vs estimated cx, cy, a, b, theta, A):"]
    for w in r["worst5"]:
        L.append(f"- #{w['index']} err {w['err_vs_clean']:.5f}: true {w['true']} est {w['est']}")
    return "\n".join(L) + "\n"


if __name__ == "__main__":
    raise SystemExit(main())
