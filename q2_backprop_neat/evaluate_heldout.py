"""Gate C: the one held-out evaluation of the frozen Q2 champions.

    python evaluate_heldout.py --verify-only   # every check; held-out data is NOT loaded
    python evaluate_heldout.py                 # the evaluation -> heldout_results.json

This is the only Q2 file that reads the held-out split. It refuses to start
(exit 2) unless:
  * heldout_results.json and heldout_failure.json do not exist (one
    evaluation only; a rerun needs explicit approval after a documented
    infrastructure failure);
  * heldout_manifest.json is committed and unchanged in git, and no tracked
    Q2 file differs from HEAD;
  * the code and the data recipe hash to what the manifest froze;
  * every manifest run verifies: selection.json sha256, champion file,
    genome and theta hashes, and load_champion's own checks.
All of that happens before any held-out array is touched. Then each
dataset's held-out split is loaded once and every champion is evaluated
once with the scaffold's predict(). Results are written in one step (no
partial file); any error after loading writes heldout_failure.json and
exits 1.
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import traceback
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from gatec_manifest import CODE, MANIFEST, RESULTS, sha  # noqa: E402

FAILURE = HERE / "heldout_failure.json"


class Refused(RuntimeError):
    pass


def manifest_committed(path: Path) -> bool:
    """Tracked in git, identical to HEAD, and no tracked Q2 file modified."""
    def git(*a):
        return subprocess.run(["git", *a], cwd=HERE, capture_output=True, text=True)
    if git("ls-files", "--error-unmatch", str(path)).returncode != 0:
        return False
    if git("diff", "--quiet", "HEAD", "--", str(path)).returncode != 0:
        return False
    return git("diff", "--quiet", "HEAD", "--", ".").returncode == 0


def verify(manifest: dict, runs_dir: Path, code_dir: Path = HERE) -> dict:
    """Every pre-evaluation check. Returns run id -> (genome, config)."""
    from champion_io import load_champion, run_config
    bad = [f for f, h in manifest["code_sha256"].items() if sha(code_dir / f) != h]
    if bad:
        raise Refused(f"code differs from the manifest: {bad}")
    if sha(code_dir / "datasets.py") != manifest["data"]["datasets_py_sha256"]:
        raise Refused("datasets.py differs from the manifest")
    nets = {}
    for run_id, r in manifest["runs"].items():
        d = runs_dir / run_id
        if (d / "failure.json").exists() or sha(d / "selection.json") != r["selection_sha256"]:
            raise Refused(f"{run_id}: selection.json differs from the manifest")
        genome, theta, sel = load_champion(d)
        if (sel["files"], sel["champion_genome_hash"], sel["theta_hash"]) != \
                (r["files"], r["champion_genome_hash"], r["theta_hash"]):
            raise Refused(f"{run_id}: champion hashes differ from the manifest")
        nets[run_id] = (genome, run_config(d))
    return nets


def load_heldout(dataset):
    """The held-out split of one dataset (the only place it is taken)."""
    from datasets import get_dataset
    _, _, X_test, y_test = get_dataset(dataset)
    return X_test, y_test


def evaluate(manifest: dict, nets: dict) -> dict:
    from network import GenomeNetwork
    from splits import sha256_array
    data, out = {}, {}
    for ds in sorted({r["dataset"] for r in manifest["runs"].values()}):
        X, y = load_heldout(ds)
        data[ds] = {"n": int(len(y)), "X_sha256": sha256_array(X), "y_sha256": sha256_array(y)}
        for run_id, r in manifest["runs"].items():
            if r["dataset"] == ds:
                genome, config = nets[run_id]
                pred = GenomeNetwork(genome, config).predict(X)
                correct = int((pred == y).sum())
                out[run_id] = {"dataset": ds, "correct": correct, "n": int(len(y)),
                               "heldout_acc": correct / len(y)}
    return {"status": "complete", "manifest_sha256": None, "data": data, "runs": out}


def write_once(path: Path, blob: str) -> None:
    """Create path with blob; never replaces an existing file."""
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    with os.fdopen(fd, "w") as fh:
        fh.write(blob)
    try:
        os.link(tmp, path)                       # fails if path exists
    finally:
        os.unlink(tmp)


def main(argv, *, manifest_path: Path = MANIFEST, results: Path = RESULTS, failure: Path = FAILURE,
         runs_dir: Path = HERE / "runs", code_dir: Path = HERE, committed=manifest_committed) -> int:
    try:
        for p in (results, failure):
            if p.exists():
                raise Refused(f"{p} exists — held-out has been evaluated (or attempted) already")
        if not manifest_path.exists():
            raise Refused(f"no {manifest_path}")
        if not committed(manifest_path):
            raise Refused(f"{manifest_path} is not committed, differs from HEAD, or a tracked Q2 file is modified")
        manifest = json.loads(manifest_path.read_text())
        nets = verify(manifest, runs_dir, code_dir)
    except Refused as e:
        print(f"refused: {e}", file=sys.stderr)
        return 2
    print(f"verified {len(nets)} champions against {manifest_path.name}: {manifest['counts']}")
    if "--verify-only" in argv:
        print("verify-only: held-out data not loaded")
        return 0
    try:
        res = evaluate(manifest, nets)
        res["manifest_sha256"] = sha(manifest_path)
        write_once(results, json.dumps(res, indent=1, sort_keys=True) + "\n")
    except BaseException as e:
        write_once(failure, json.dumps({"status": "failed", "error": f"{type(e).__name__}: {e}",
                                        "traceback": traceback.format_exc()}, indent=1))
        print(f"FAILED after loading held-out: {e} — see {failure}", file=sys.stderr)
        return 1
    print(f"wrote {results}: {len(res['runs'])} champions evaluated once")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
