"""The frozen Gate C entries: what is scored, where it comes from, how it loads.

Shared by gatec_manifest.py (which hashes everything) and evaluate_heldout.py
(which verifies the hashes, then scores). See GATE_C_PLAN.md.
"""

from __future__ import annotations

import hashlib
import importlib.util
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

SELECTED = "A_haiku_c4_r3"
FORMAL = [f"A_haiku_c4_r{k}" for k in range(1, 6)] + [f"B_haiku_c8_r{k}" for k in range(1, 6)]

# Every file whose content can change a held-out score (relative to q3_v3/).
TOOLING = ["evaluate_heldout.py", "gatec_entries.py", "tasks/ellipses.py", "data.py",
           "baselines.py", "vae.py", "evo/loop.py", "splits.py", "analyze_ab.py"]

ENTRIES = (
    [{"name": "student", "kind": "module", "path": "student.py"},
     {"name": "mean", "kind": "baseline_mean", "path": None},
     {"name": "pca_k6", "kind": "baseline_pca", "path": None},
     {"name": "vae_cached_incumbent", "kind": "vae", "path": "baseline_cache/vae_k6.npz"},
     {"name": "vae_honest_seed100", "kind": "vae", "path": "frozen/honest_vae_k6_seed100.npz"},
     {"name": "seed_program", "kind": "seed", "path": None}]
    + [{"name": rid, "kind": "candidate", "path": f"runs/{rid}/best.py",
        "arm": rid[0], "selected": rid == SELECTED} for rid in FORMAL]
)


def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def sha256_file(rel: str) -> str:
    return sha256_bytes((HERE / rel).read_bytes())


def entry_hash(e: dict) -> str | None:
    """Content hash of the entry's own frozen artifact (None: code-only, covered by TOOLING)."""
    if e["kind"] == "seed":
        from tasks import ellipses
        return sha256_bytes(ellipses.SEED.encode())
    return sha256_file(e["path"]) if e["path"] else None


def load(e: dict):
    """Fresh (encode, decode) for an entry."""
    import baselines
    from evo.loop import compile_candidate
    from tasks import ellipses
    from vae import VAE
    k = e["kind"]
    if k == "module":
        spec = importlib.util.spec_from_file_location(f"gatec_{e['name']}", HERE / e["path"])
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod.fns()
    if k == "baseline_mean":
        return baselines.mean_fns()
    if k == "baseline_pca":
        return baselines.pca_fns()
    if k == "vae":
        return baselines.vae_fns(VAE.load(HERE / e["path"]))
    if k in ("seed", "candidate"):
        code = ellipses.SEED if k == "seed" else (HERE / e["path"]).read_text()
        fns = compile_candidate(code, ellipses.ENTRY_POINT, isolated=ellipses.ISOLATED_NAMESPACES)
        if fns is None:
            raise RuntimeError(f"{e['name']}: does not compile to (encode, decode)")
        return fns
    raise ValueError(f"unknown entry kind {k!r}")
