"""Gate C: the ONE-SHOT held-out evaluation. The only Q3 code we wrote that reads HELD_OUT.

    cd q3_v3 && env -u OPENROUTER_API_KEY ../.venv/bin/python evaluate_heldout.py

Run it once, after Gate C approval. It refuses, before touching any held-out
data, if:
  - OPENROUTER_API_KEY is set (it executes model-written champions);
  - the output directory heldout/ already exists (one shot only);
  - the manifest was built from a dirty tree, or the tree now has changes
    other than untracked heldout/ output, or the manifest is not committed;
  - any entry or tooling file differs from its sha256 in heldout_manifest.json.
Then it scores every manifest entry with the shipped evaluator on HELD_OUT,
checks each against an independent per-image recomputation (1e-12), reports a
95% interval over the 256 images, the oracle floor, and arm A vs B as
DESCRIPTIVE ONLY. Results are written once (exclusive create). A failed check
after scoring is recorded in the results and exits non-zero; it is never
hidden or silently rerun.

    --dry-run-validation OUT   same pipeline on the seed-300 validation set,
                               into a new directory OUT (tests; no HELD_OUT)
"""

from __future__ import annotations

import argparse
import json
import math
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import gatec_entries as G  # noqa: E402

MANIFEST = HERE / "heldout_manifest.json"
HELDOUT_DIR = HERE / "heldout"
OUTPUT_OK = ("?? q3_v3/heldout/",)


class Refused(RuntimeError):
    pass


def _git(*a) -> str:
    return subprocess.run(["git", *a], cwd=HERE, capture_output=True, text=True).stdout


def preflight(man_path: Path, images: str, out_dir: Path) -> dict:
    """Every refusal. Touches no held-out data."""
    if "OPENROUTER_API_KEY" in os.environ:
        raise Refused("OPENROUTER_API_KEY is set; unset it first")
    if out_dir.exists():
        raise Refused(f"{out_dir} already exists (one-shot)")
    if not man_path.exists():
        raise Refused(f"no manifest at {man_path}")
    man = json.loads(man_path.read_text())
    if images == "HELD_OUT":
        if man.get("git_dirty"):
            raise Refused(f"manifest was built from a dirty tree: {man['git_dirty']}")
        try:
            rel = man_path.resolve().relative_to(HERE).as_posix()   # git pathspecs are cwd-relative
        except ValueError:
            raise Refused("manifest is not inside q3_v3/") from None
        if _git("ls-files", "--error-unmatch", rel).strip() != rel or _git("status", "--porcelain", "--", rel):
            raise Refused("manifest is not committed unchanged")
        extra = [l for l in _git("status", "--porcelain").splitlines() if not l.startswith(OUTPUT_OK)]
        if extra:
            raise Refused(f"working tree has changes: {extra}")
    bad = [f for f, h in man["tooling_sha256"].items() if G.sha256_file(f) != h]
    if set(man["tooling_sha256"]) != set(G.TOOLING):
        bad.append("tooling file list differs from gatec_entries.TOOLING")
    names = [e["name"] for e in man["entries"]]
    if names != [e["name"] for e in G.ENTRIES]:
        bad.append("entry list differs from gatec_entries.ENTRIES")
    for e in man["entries"]:
        if G.entry_hash(e) != e["sha256"]:
            bad.append(f"entry {e['name']}")
    sel = [e["name"] for e in man["entries"] if e.get("selected")]
    if sel != [man["selection"]["selected"]] or sel != [G.SELECTED]:
        bad.append(f"selected entries {sel}")
    if bad:
        raise Refused(f"hash/manifest mismatch: {bad}")
    return man


def per_image(fns, X: np.ndarray, clip: float) -> np.ndarray:
    """Independent recomputation: per-image MSE, same clipping rule."""
    enc, dec = fns
    out = np.empty(len(X))
    for i, row in enumerate(X):
        img = [float(a) for a in row]
        try:
            z = [float(a) for a in enc(list(img))]
            if len(z) != 6 or not all(math.isfinite(a) for a in z):
                return np.full(len(X), np.inf)
            q = np.asarray([float(a) for a in dec(list(z))])
        except Exception:          # same outcome as the shipped evaluator: -inf
            return np.full(len(X), np.inf)
        if q.shape != (256,) or not np.all(np.isfinite(q)):
            return np.full(len(X), np.inf)
        out[i] = np.minimum((q - np.asarray(img)) ** 2, clip).mean()
    return out


def summarise(scores: np.ndarray) -> dict:
    n = len(scores)
    m = float(scores.mean())
    se = float(scores.std(ddof=1) / math.sqrt(n))
    return {"mean": m, "se": se, "ci95": [m - 1.96 * se, m + 1.96 * se], "n_images": n}


def evaluate(man: dict, images: str) -> dict:
    import data
    import splits
    from analyze_ab import describe
    from tasks import ellipses
    if images == "HELD_OUT":
        C, X = data.HELD_OUT_CLEAN, data.HELD_OUT
    else:
        _, C, X = splits.load("validation")
    res = {"images": images, "n_images": int(len(X)), "entries": [], "checks": []}
    for e in man["entries"]:
        fns = G.load(e)
        score = ellipses.evaluate(fns, images=X)
        pi = per_image(G.load(e), X, ellipses.CLIP)
        indep = -float(pi.mean()) if np.all(np.isfinite(pi)) else float("-inf")
        ok = (score == indep == float("-inf")) or abs(score - indep) <= 1e-12
        rec = {"name": e["name"], "kind": e["kind"], "score": score, "independent": indep,
               "agree": ok}
        if np.all(np.isfinite(pi)):
            rec["per_image"] = summarise(-pi)
        for k in ("arm", "selected", "recorded_public", "recorded_validation"):
            if k in e:
                rec[k] = e[k]
        res["entries"].append(rec)
        if not ok:
            res["checks"].append(f"{e['name']}: evaluator {score!r} vs independent {indep!r}")
    o = -((C - X) ** 2).mean(axis=1)
    res["oracle"] = {"score": float(o.mean()), "per_image": summarise(o),
                     "note": "true clean render vs noisy images: noise floor, reference only"}
    arms = {a: [r["score"] for r in res["entries"] if r.get("arm") == a] for a in ("A", "B")}
    da, db = describe(arms["A"]), describe(arms["B"])
    res["arm_comparison_descriptive_only"] = {
        "label": "DESCRIPTIVE ONLY - transfer check; the Gate A verdict is final on PUBLIC",
        "A": da, "B": db, "B_minus_A": {"median": db["median"] - da["median"],
                                        "mean": db["mean"] - da["mean"]}}
    return res


def report(res: dict, man: dict) -> str:
    L = [f"# Gate C one-shot evaluation on {res['images']} (n = {res['n_images']})", "",
         f"manifest built at `{man['built_at_commit']}`; selected champion "
         f"**{man['selection']['selected']}** (validation {man['selection']['selected_validation']:+.6f}). "
         "Higher is better. 95% interval over images.", "",
         "| entry | score | 95% interval | PUBLIC (recorded) | validation (recorded) |", "|---|---|---|---|---|"]
    for r in sorted(res["entries"], key=lambda r: -r["score"]):
        ci = r.get("per_image", {}).get("ci95")
        L.append(f"| {r['name']}{'  <- SELECTED' if r.get('selected') else ''} | {r['score']:+.6f} | "
                 + (f"[{ci[0]:+.6f}, {ci[1]:+.6f}]" if ci else "–") + " | "
                 + (f"{r['recorded_public']:+.6f}" if "recorded_public" in r else "–") + " | "
                 + (f"{r['recorded_validation']:+.6f}" if "recorded_validation" in r else "–") + " |")
    o = res["oracle"]
    L += ["", f"Oracle floor (clean render): {o['score']:+.6f}", "",
          f"## Arm A vs B on {res['images']}: {res['arm_comparison_descriptive_only']['label']}", ""]
    ac = res["arm_comparison_descriptive_only"]
    for a in ("A", "B"):
        d = ac[a]
        L.append(f"- {a}: median {d['median']:+.6f}, mean {d['mean']:+.6f}, range "
                 f"[{d['min']:+.6f}, {d['max']:+.6f}], IQR {d['iqr']:.6f}")
    L.append(f"- B−A: median {ac['B_minus_A']['median']:+.6f}, mean {ac['B_minus_A']['mean']:+.6f}")
    L += ["", f"Independent per-image recomputation agrees for all entries: {not res['checks']}"
              + (f" — FAILURES: {res['checks']}" if res["checks"] else "")]
    return "\n".join(L) + "\n"


def run(man_path: Path = MANIFEST, images: str = "HELD_OUT", out_dir: Path = HELDOUT_DIR) -> int:
    try:
        man = preflight(man_path, images, out_dir)
    except Refused as exc:
        print(f"REFUSED: {exc}")
        return 2
    res = evaluate(man, images)
    res.update(manifest_sha256=G.sha256_bytes(man_path.read_bytes()),
               evaluated_utc=datetime.now(timezone.utc).isoformat(timespec="seconds"),
               commit=_git("rev-parse", "HEAD").strip(), status="ok" if not res["checks"] else "check_failed")
    out_dir.mkdir(parents=False, exist_ok=False)
    name = "heldout_results.json" if images == "HELD_OUT" else "results.json"
    with open(out_dir / name, "x") as fh:
        fh.write(json.dumps(res, indent=1) + "\n")
    with open(out_dir / ("heldout_report.md" if images == "HELD_OUT" else "report.md"), "x") as fh:
        fh.write(report(res, man))
    print(report(res, man))
    return 0 if not res["checks"] else 1


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--manifest", default=str(MANIFEST))
    ap.add_argument("--dry-run-validation", metavar="OUT", default=None)
    a = ap.parse_args()
    if a.dry_run_validation:
        out = Path(a.dry_run_validation).resolve()
        if out == HELDOUT_DIR.resolve():
            print("REFUSED: the dry run may not write the held-out output directory")
            return 2
        return run(Path(a.manifest), "validation", out)
    if Path(a.manifest).resolve() != MANIFEST.resolve():
        print("REFUSED: the held-out evaluation uses only the committed heldout_manifest.json")
        return 2
    return run(MANIFEST, "HELD_OUT", HELDOUT_DIR)


if __name__ == "__main__":
    raise SystemExit(main())
