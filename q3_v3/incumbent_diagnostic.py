"""Is the incumbent VAE's PUBLIC score rational? A free, local diagnostic.

    python incumbent_diagnostic.py [--out diagnostics/incumbent]

Separate from student development and from optimizer selection: nothing
here is imported by student.py or by the loop. It is the only Q3 code that
reads PUBLIC_PARAMS / PUBLIC_CLEAN, and only to measure the noise floor and
to resample PUBLIC's noise. HELD_OUT is not touched.

Hypothesis under test
  H: a clean six-parameter reconstruction scores about -sigma^2 = -0.0100
     against the noisy images; the cached VAE's ~-0.0051 on PUBLIC is an
     in-sample number (it was trained on PUBLIC itself) obtained by
     reproducing PUBLIC's particular noise, and does not carry over to
     fresh images.
  Falsifiers: the cached VAE keeps ~-0.005 on fresh images or on PUBLIC's
  ellipses with new noise; or a VAE trained only on fresh data reaches it
  out of sample; or the incumbent's residual is uncorrelated with the
  noise (noise-reproduction coefficient ~0).

Noise-reproduction coefficient: with R the reconstruction, C the clean image
and N = X - C the noise, kappa = <R - C, N> / <N, N>. A model that
reproduces a fraction kappa of each image's noise pushes the noisy-target
MSE below sigma^2 by about 2*kappa*sigma^2. A model that sees only one
image and generalises keeps kappa near zero on fresh data (a 6-parameter
fit to one image can absorb about 6/256 = 0.023 of its noise).

Pre-declared models (no selection among them):
  cached        baseline_cache/vae_k6.npz (trained on PUBLIC, 4000 epochs)
  retrained     same config retrained from seed 0 - must equal the cache
  honest_4000   same config, trained on seed 100 (n 2048), 4000 epochs
  honest_250    same, 250 epochs (= the incumbent's 4000 Adam steps)
  replica_128   same config trained on fresh seed 101 (n 128), 4000 epochs:
                the incumbent's protocol replayed on images that are not PUBLIC
  sweep_k{1,2,3} same config on PUBLIC with latent size 1, 2, 3 (cheap)
"""

from __future__ import annotations

import argparse
import hashlib
import json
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
from tasks import ellipses  # noqa: E402
from vae import VAE  # noqa: E402

SIGMA = data.SIGMA


def mse(R, X):
    return float(np.mean(np.minimum((np.asarray(R) - np.asarray(X)) ** 2, ellipses.CLIP)))


def kappa(R, C, X):
    N = X - C
    return float(np.sum((R - C) * N) / np.sum(N * N))


def recon(model, X):
    return model.decode(model.encode(X))


def describe(model, name, sets):
    """Scores of one model on every named (clean, noisy) set."""
    out = {}
    for sname, (C, X) in sets.items():
        R = recon(model, X)
        out[sname] = {"score": -mse(R, X), "mse_vs_clean": mse(R, C),
                      "kappa": kappa(R, C, X)}
    return out


def train(X, epochs, latent=data.LATENT, seed=baselines.VAE_SEED):
    m = VAE(ambient=data.AMBIENT, hidden=baselines.VAE_HIDDEN, latent=latent,
            beta=baselines.VAE_BETA, seed=seed)
    t = time.time()
    m.train(X, epochs=epochs)
    return m, time.time() - t


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(HERE / "diagnostics" / "incumbent"))
    out = Path(ap.parse_args().out)
    if out.exists():
        raise SystemExit(f"refusing to overwrite {out}")

    res = {"seeds": {k: v[:2] for k, v in splits.SETS.items()},
           "renoise_seeds": list(splits.RENOISE_SEEDS), "sigma": SIGMA,
           "commit": subprocess.run(["git", "rev-parse", "HEAD"], cwd=HERE,
                                    capture_output=True, text=True).stdout.strip()}

    # sets: name -> (clean, noisy)
    P_C, P_X = data.PUBLIC_CLEAN, data.PUBLIC
    sets = {"PUBLIC": (P_C, P_X)}
    for s in splits.RENOISE_SEEDS:
        rng = np.random.default_rng(s)
        sets[f"PUBLIC_renoise_{s}"] = (P_C, P_C + SIGMA * rng.standard_normal(P_C.shape))
    for name in ("vae_fresh", "validation"):
        _, C, X = splits.load(name)
        sets[name] = (C, X)

    # 1-2. evaluator agreement and the oracle floor
    cached = baselines.vae_model()
    res["cached_npz_sha256"] = hashlib.sha256(
        (baselines.CACHE / "vae_k6.npz").read_bytes()).hexdigest()
    ev = ellipses.evaluate(baselines.vae_fns(cached))
    res["cached_public_score_evaluator"] = ev
    res["cached_public_score_vectorised"] = -mse(recon(cached, P_X), P_X)
    res["render_params_equals_clean"] = bool(np.allclose(
        data.render(data.PUBLIC_PARAMS), P_C, atol=0, rtol=0))
    res["oracle"] = {k: {"score": -mse(C, X), "noise_var": float(np.var(X - C))}
                     for k, (C, X) in sets.items()}

    # 3-4. cached VAE everywhere
    res["models"] = {"cached": describe(cached, "cached", sets)}

    # reproducibility of the cache
    retrained, dt = train(P_X, baselines.VAE_EPOCHS)
    same = all(np.array_equal(a, b) for a, b in zip(
        [*retrained.eW, *retrained.eb, *retrained.dW, *retrained.db],
        [*cached.eW, *cached.eb, *cached.dW, *cached.db]))
    res["retrained_equals_cache"] = same                 # bitwise
    res["retrained_max_abs_weight_diff"] = max(float(np.abs(a - b).max()) for a, b in zip(
        [*retrained.eW, *retrained.eb, *retrained.dW, *retrained.db],
        [*cached.eW, *cached.eb, *cached.dW, *cached.db]))
    res["retrained_public_score"] = ellipses.evaluate(baselines.vae_fns(retrained))
    res["retrain_seconds"] = dt

    # 5. honest VAEs and the protocol replica
    _, _, X_tr = splits.load("honest_vae_train")
    _, C_rep, X_rep = splits.load("vae_insample_128")
    timings = {}
    for name, X, ep in (("honest_4000", X_tr, 4000), ("honest_250", X_tr, 250),
                        ("replica_128", X_rep, 4000)):
        m, timings[name] = train(X, ep)
        res["models"][name] = describe(m, name, {**sets,
                                                 "replica_train_set": (C_rep, X_rep)})
    # optional latent sweep on PUBLIC (the incumbent's protocol)
    for k in (1, 2, 3):
        m, timings[f"sweep_k{k}"] = train(P_X, baselines.VAE_EPOCHS, latent=k)
        res["models"][f"sweep_k{k}"] = describe(m, f"sweep_k{k}", sets)
    res["train_seconds"] = timings
    res["n_params_k6"] = int(sum(p.size for p in cached._params))
    res["n_public_targets"] = int(P_X.size)

    out.mkdir(parents=True)
    (out / "results.json").write_text(json.dumps(res, indent=1) + "\n")
    (out / "summary.md").write_text(summary(res))
    print(summary(res))
    print(f"wrote {out}/results.json and summary.md")
    return 0


def summary(r) -> str:
    renoise = [k for k in r["oracle"] if k.startswith("PUBLIC_renoise")]

    def row(model, sname):
        d = r["models"][model][sname]
        return f"{d['score']:+.5f} | {d['mse_vs_clean']:.5f} | {d['kappa']:+.3f}"

    def renoise_row(model):
        v = np.array([r["models"][model][k]["score"] for k in renoise])
        kp = np.array([r["models"][model][k]["kappa"] for k in renoise])
        mc = np.array([r["models"][model][k]["mse_vs_clean"] for k in renoise])
        return (f"{v.mean():+.5f} (range {v.min():+.5f}..{v.max():+.5f}) | "
                f"{mc.mean():.5f} | {kp.mean():+.3f}")

    L = ["# Incumbent VAE diagnostic", "",
         f"commit `{r['commit']}`; cache sha256 `{r['cached_npz_sha256'][:16]}…`; "
         f"sigma = {r['sigma']}; generated by `incumbent_diagnostic.py`.", "",
         "score = -MSE against the noisy images (the task metric); "
         "mse_vs_clean = MSE against the noise-free render; "
         "kappa = fraction of the image's own noise reproduced.", "",
         "## Floor and evaluator agreement", "",
         f"- cached VAE on PUBLIC, shipped evaluator: {r['cached_public_score_evaluator']:+.6f}; "
         f"independent vectorised recomputation: {r['cached_public_score_vectorised']:+.6f}",
         f"- render(PUBLIC_PARAMS) == PUBLIC_CLEAN exactly: {r['render_params_equals_clean']}",
         f"- oracle (true clean image) on PUBLIC: {r['oracle']['PUBLIC']['score']:+.6f}; "
         f"on fresh `vae_fresh`: {r['oracle']['vae_fresh']['score']:+.6f}; "
         f"on `validation`: {r['oracle']['validation']['score']:+.6f}",
         f"- retraining the incumbent from seed 0 reproduces the cached weights bit-for-bit: "
         f"{r['retrained_equals_cache']}; max |weight difference| "
         f"{r.get('retrained_max_abs_weight_diff', float('nan')):.1e}; retrained PUBLIC score "
         f"{r.get('retrained_public_score', float('nan')):+.6f} ({r['retrain_seconds']:.1f} s)",
         f"- incumbent parameters: {r['n_params_k6']:,}; PUBLIC target values: "
         f"{r['n_public_targets']:,}", "",
         "## Models (score | mse_vs_clean | kappa)", "",
         "| model | trained on | PUBLIC | PUBLIC, new noise (5 draws) | fresh `vae_fresh` | `validation` |",
         "|---|---|---|---|---|---|"]
    trained_on = {"cached": "PUBLIC", "honest_4000": "seed 100, n 2048",
                  "honest_250": "seed 100, n 2048 (250 ep)",
                  "replica_128": "seed 101, n 128",
                  "sweep_k1": "PUBLIC, k=1", "sweep_k2": "PUBLIC, k=2",
                  "sweep_k3": "PUBLIC, k=3"}
    for m in r["models"]:
        L.append(f"| {m} | {trained_on[m]} | {row(m, 'PUBLIC')} | {renoise_row(m)} | "
                 f"{row(m, 'vae_fresh')} | {row(m, 'validation')} |")
    rp = r["models"]["replica_128"]["replica_train_set"]
    L += ["", f"replica_128 on its own 128 training images: score {rp['score']:+.5f}, "
              f"mse_vs_clean {rp['mse_vs_clean']:.5f}, kappa {rp['kappa']:+.3f}", ""]
    return "\n".join(L) + "\n"


if __name__ == "__main__":
    raise SystemExit(main())
