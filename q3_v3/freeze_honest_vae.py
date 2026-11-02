"""Train the honest VAE once and freeze its weights for Gate C.

    python freeze_honest_vae.py

Same configuration as `incumbent_diagnostic.py` / `student_eval.py`
(the incumbent's architecture, beta, epochs and seed) trained only on the
fresh `honest_vae_train` set (seed 100, n 2048). Writes
frozen/honest_vae_k6_seed100.npz and refuses to overwrite it. Verifies that
the saved-and-reloaded model reproduces the previously recorded validation
and PUBLIC scores exactly (diagnostics/student/*.json); exits non-zero if not.
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import baselines  # noqa: E402
import data  # noqa: E402
import splits  # noqa: E402
from tasks import ellipses  # noqa: E402
from vae import VAE  # noqa: E402

OUT = HERE / "frozen" / "honest_vae_k6_seed100.npz"
RECORD = "vae k=6 honest (trained on seed 100)"


def main() -> int:
    if OUT.exists():
        print(f"REFUSED: {OUT} exists")
        return 1
    _, _, X = splits.load("honest_vae_train")
    m = VAE(ambient=data.AMBIENT, hidden=baselines.VAE_HIDDEN, latent=data.LATENT,
            beta=baselines.VAE_BETA, seed=baselines.VAE_SEED)
    m.train(X, epochs=4000)
    OUT.parent.mkdir(exist_ok=True)
    m.save(OUT)
    loaded = VAE.load(OUT)
    _, _, val = splits.load("validation")
    got = {"validation": ellipses.evaluate(baselines.vae_fns(loaded), images=val),
           "public": ellipses.evaluate(baselines.vae_fns(loaded))}
    want = {"validation": json.loads((HERE / "diagnostics/student/validation.json").read_text())
            ["scores"][RECORD]["score"],
            "public": json.loads((HERE / "diagnostics/student/public.json").read_text())
            ["scores"][RECORD]["score"]}
    print(f"wrote {OUT} sha256 {hashlib.sha256(OUT.read_bytes()).hexdigest()}")
    for k in got:
        print(f"  {k}: reloaded {got[k]!r}  recorded {want[k]!r}  equal {got[k] == want[k]}")
    if got != want:
        print("FAILED: frozen weights do not reproduce the recorded scores")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
