"""Build the frozen Gate C manifest (heldout_manifest.json). Does not touch HELD_OUT.

    python gatec_manifest.py                 # writes q3_v3/heldout_manifest.json

Records: the commit and tree state it was built from; the selection rule and
its recomputation from analysis/ab_final/results.json; the sha256 of every
entry and every file that can change a held-out score; the held-out seed and
size with the disjointness evidence; and the exact one-shot command.
Refuses to overwrite a manifest, refuses a dirty tree (unless --allow-dirty,
for tests writing elsewhere; such a manifest is refused by the evaluator in
HELD_OUT mode), and exits non-zero if the selection recomputation disagrees.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import gatec_entries as G  # noqa: E402

DEFAULT = HERE / "heldout_manifest.json"
COMMAND = "cd q3_v3 && env -u OPENROUTER_API_KEY ../.venv/bin/python evaluate_heldout.py"
RULE = ("Among the 10 formal Gate A runs, the champion with the best fresh-validation score "
        "(seed 300, n 512, analysis/ab_final/results.json); ties to the earlier run. "
        "Mock and smoke runs excluded. Fixed after validation scores were visible; no HELD_OUT "
        "information existed.")


def git(*a) -> str:
    return subprocess.run(["git", *a], cwd=HERE, capture_output=True, text=True, check=True).stdout


def build(out: Path, allow_dirty: bool = False) -> dict:
    import data
    import splits
    if out.exists():
        raise SystemExit(f"REFUSED: {out} exists")
    dirty = git("status", "--porcelain").splitlines()
    if dirty and not allow_dirty:
        raise SystemExit(f"REFUSED: working tree is dirty: {dirty}")

    ab_path = HERE / "analysis" / "ab_final" / "results.json"
    ab = json.loads(ab_path.read_text())
    if ab["primary"]["status"] != "complete":
        raise SystemExit("REFUSED: Gate A final analysis is not complete")
    rows = {r["run_id"]: r for r in ab["rows"]}
    order = sorted(G.FORMAL, key=lambda rid: (-rows[rid]["validation_score"], G.FORMAL.index(rid)))
    if order[0] != G.SELECTED:
        raise SystemExit(f"FAILED: best-validation run is {order[0]}, not {G.SELECTED}")

    entries = []
    for e in G.ENTRIES:
        rec = dict(e, sha256=G.entry_hash(e))
        if e["kind"] == "candidate":
            rec.update(recorded_public=rows[e["name"]]["public_score"],
                       recorded_validation=rows[e["name"]]["validation_score"],
                       audit_verdict=rows[e["name"]]["audit_verdict"])
            if rec["audit_verdict"] != "PASS":
                raise SystemExit(f"FAILED: {e['name']} audit verdict {rec['audit_verdict']}")
        entries.append(rec)

    reg = splits.all_seeds()
    man = {
        "schema": 1,
        "created_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "built_at_commit": git("rev-parse", "HEAD").strip(),
        "git_dirty": dirty,
        "selection": {"rule": RULE, "selected": G.SELECTED,
                      "selected_validation": rows[G.SELECTED]["validation_score"],
                      "selected_public": rows[G.SELECTED]["public_score"],
                      "runner_up": order[1],
                      "runner_up_validation": rows[order[1]]["validation_score"],
                      "validation_ranking": order,
                      "source": "analysis/ab_final/results.json",
                      "source_sha256": G.sha256_file("analysis/ab_final/results.json")},
        "entries": entries,
        "oracle": "true clean render vs noisy images on the evaluated set (noise floor; reference only)",
        "tooling_sha256": {f: G.sha256_file(f) for f in G.TOOLING},
        "heldout": {"seed": data.HELD_OUT_SEED, "n": data.HELD_OUT_N,
                    "registry_seeds": reg, "public_seed": data.PUBLIC_SEED,
                    "seed_disjoint_from_registry": data.HELD_OUT_SEED not in reg,
                    "splits_check_failures": splits.check(),
                    "access_before_gate_c": "none: no Q3 code we wrote reads HELD_OUT* before "
                                            "evaluate_heldout.py (test_q3.py AST check); "
                                            "`import data` materialises it in memory only"},
        "metric": "tasks/ellipses.py::evaluate (negative per-pixel MSE vs noisy images); "
                  "independent per-image recomputation must agree to 1e-12; 95% interval = "
                  "mean +/- 1.96 SE over images",
        "arm_comparison": "DESCRIPTIVE ONLY (medians, means, B-A); Gate A verdict is final on PUBLIC",
        "command": COMMAND,
        "results_path": "heldout/heldout_results.json",
    }
    if not man["heldout"]["seed_disjoint_from_registry"] or man["heldout"]["splits_check_failures"]:
        raise SystemExit("FAILED: held-out seed not disjoint from the registry")
    out.write_text(json.dumps(man, indent=1) + "\n")
    return man


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default=str(DEFAULT))
    ap.add_argument("--allow-dirty", action="store_true", help="tests only")
    a = ap.parse_args()
    out = Path(a.out)
    if a.allow_dirty and out.resolve() == DEFAULT.resolve():
        raise SystemExit("REFUSED: --allow-dirty may not write the real manifest")
    man = build(out, a.allow_dirty)
    print(f"wrote {out}")
    print(f"  built at {man['built_at_commit']}  dirty {man['git_dirty']}")
    print(f"  selected {man['selection']['selected']} (validation {man['selection']['selected_validation']:+.6f})")
    for e in man["entries"]:
        print(f"  {e['name']:24s} {e['kind']:14s} {e['sha256'] or '(code: tooling hashes)'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
