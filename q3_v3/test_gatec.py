"""Tests for the Gate C tooling. Never evaluates HELD_OUT.

    python test_gatec.py

- the manifest builder: selection recomputed independently, entry and tooling
  hashes, held-out seed disjointness, overwrite refusal;
- a full dry run of evaluate_heldout.py on the seed-300 validation set into a
  temporary directory: every entry must reproduce its previously recorded
  validation score exactly (recorded by student_eval.py, analyze_ab.py and
  race_public.py: independent code paths), and the per-image recomputation
  must agree;
- one-shot, hash-mismatch and selection refusals;
- HELD_OUT-mode refusals run in a subprocess in which data.HELD_OUT and
  data.HELD_OUT_CLEAN are replaced by tripwires that raise on any access, so
  a passing refusal test proves no held-out data was touched.
Exits non-zero if any check fails.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import evaluate_heldout as EH  # noqa: E402
import gatec_entries as G  # noqa: E402
import gatec_manifest as GM  # noqa: E402

RESULTS = []
ENV = {k: v for k, v in os.environ.items() if k != "OPENROUTER_API_KEY"}


def check(name, cond, detail=""):
    RESULTS.append((name, bool(cond)))
    detail = str(detail)
    print(f"  {'ok  ' if cond else 'FAIL'} {name}" + (f"  [{detail[:300]}]" if detail and not cond else ""))


def snapshot(d: Path) -> dict:
    return {str(p.relative_to(d)): p.read_bytes() for p in sorted(d.rglob("*")) if p.is_file()}


TRIPWIRE = r'''
import sys, json
sys.path.insert(0, {here!r})
class Boom:
    def _b(self, *a, **k): raise RuntimeError("BOOM: held-out data accessed")
    __iter__ = __len__ = __getitem__ = __array__ = __float__ = _b
    def __getattr__(self, name): raise RuntimeError("BOOM: held-out data accessed")
import data
data.HELD_OUT = Boom(); data.HELD_OUT_CLEAN = Boom()
import evaluate_heldout as EH
from pathlib import Path
rc = EH.run(Path({man!r}), "HELD_OUT", Path({out!r}))
print("RC", rc)
'''


def tripwire_run(man: Path, out: Path, env: dict) -> subprocess.CompletedProcess:
    code = TRIPWIRE.format(here=str(HERE), man=str(man), out=str(out))
    return subprocess.run([sys.executable, "-c", code], cwd=HERE, env=env, capture_output=True, text=True)


def main() -> int:
    if "OPENROUTER_API_KEY" in os.environ:
        print("unset OPENROUTER_API_KEY first")
        return 1
    real_heldout_before = (HERE / "heldout").exists()
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)

        print("manifest builder")
        man_p = tmp / "manifest.json"
        man = GM.build(man_p, allow_dirty=True)
        ab = json.loads((HERE / "analysis/ab_final/results.json").read_text())
        best = max((r for r in ab["rows"]), key=lambda r: r["validation_score"])["run_id"]
        check("selection recomputed independently: best fresh validation is A_haiku_c4_r3",
              best == G.SELECTED == man["selection"]["selected"], best)
        names = [e["name"] for e in man["entries"]]
        check("16 entries: student, 4 baselines, seed program, 10 formal champions",
              len(names) == 16 and names[:6] == ["student", "mean", "pca_k6", "vae_cached_incumbent",
                                                 "vae_honest_seed100", "seed_program"]
              and sorted(names[6:]) == sorted(G.FORMAL), names)
        check("exactly one selected entry, arms 5/5",
              [e["name"] for e in man["entries"] if e.get("selected")] == ["A_haiku_c4_r3"]
              and sum(e.get("arm") == "A" for e in man["entries"]) == 5
              and sum(e.get("arm") == "B" for e in man["entries"]) == 5)
        ok = all(e["sha256"] == hashlib.sha256((HERE / e["path"]).read_bytes()).hexdigest()
                 for e in man["entries"] if e["path"])
        check("entry hashes match the files (independent hashlib)", ok)
        check("student hash is the frozen 3f4115e6...", next(e for e in man["entries"]
              if e["name"] == "student")["sha256"].startswith("3f4115e6c86d0eaf"))
        check("all champions' audits PASS in the manifest",
              all(e["audit_verdict"] == "PASS" for e in man["entries"] if e["kind"] == "candidate"))
        h = man["heldout"]
        check("held-out seed 999 / n 256, disjoint from the registry and from PUBLIC",
              h["seed"] == 999 and h["n"] == 256 and h["seed_disjoint_from_registry"]
              and h["seed"] not in h["registry_seeds"] and h["seed"] != h["public_seed"]
              and h["splits_check_failures"] == [])
        try:
            GM.build(man_p, allow_dirty=True)
            refused = False
        except SystemExit:
            refused = True
        check("builder refuses to overwrite a manifest", refused)
        r = subprocess.run([sys.executable, "gatec_manifest.py", "--allow-dirty"], cwd=HERE, env=ENV,
                           capture_output=True, text=True)
        check("builder refuses --allow-dirty for the real manifest path",
              r.returncode != 0 and "REFUSED" in (r.stdout + r.stderr))

        print("dry run on validation (no HELD_OUT)")
        out = tmp / "dry"
        r = subprocess.run([sys.executable, "evaluate_heldout.py", "--manifest", str(man_p),
                            "--dry-run-validation", str(out)], cwd=HERE, env=ENV,
                           capture_output=True, text=True)
        check("dry run exits 0 and writes results.json + report.md",
              r.returncode == 0 and (out / "results.json").exists() and (out / "report.md").exists(),
              r.stdout[-400:] + r.stderr[-400:])
        res = json.loads((out / "results.json").read_text())
        sv = json.loads((HERE / "diagnostics/student/validation.json").read_text())["scores"]
        race = {x["entry"]: x["validation"] for x in
                json.loads((HERE / "diagnostics/race_public/race_table.json").read_text())["rows"]}
        want = {"student": sv["student V2 (frozen)"]["score"],
                "mean": sv["mean (fit on PUBLIC)"]["score"],
                "pca_k6": sv["pca k=6 (fit on PUBLIC)"]["score"],
                "vae_cached_incumbent": sv["vae k=6 cached (trained on PUBLIC)"]["score"],
                "vae_honest_seed100": sv["vae k=6 honest (trained on seed 100)"]["score"],
                "seed_program": race["seed program"]}
        want.update({e["name"]: e["recorded_validation"] for e in man["entries"] if e["kind"] == "candidate"})
        got = {e["name"]: e["score"] for e in res["entries"]}
        diff = {k: (got[k], want[k]) for k in want if got.get(k) != want[k]}
        check("every entry reproduces its recorded validation score exactly (16/16)",
              not diff and len(got) == 16, diff)
        check("independent per-image recomputation agrees for every entry",
              res["checks"] == [] and all(e["agree"] for e in res["entries"]) and res["status"] == "ok")
        check("oracle reproduces the recorded validation floor",
              res["oracle"]["score"] == race["oracle: true clean render (floor, reference)"])
        check("arm comparison is labelled DESCRIPTIVE ONLY",
              res["arm_comparison_descriptive_only"]["label"].startswith("DESCRIPTIVE ONLY"))
        check("dry run evaluated the validation set (images = validation, n = 512)",
              res["images"] == "validation" and res["n_images"] == 512)

        print("one-shot and hash refusals")
        before = snapshot(out)
        rc = EH.run(man_p, "validation", out)
        check("second run into an existing output is refused (exit 2), files unchanged",
              rc == 2 and snapshot(out) == before)
        for label, mutate in (
                ("entry hash changed", lambda m: m["entries"][7].update(sha256="0" * 64)),
                ("tooling hash changed", lambda m: m["tooling_sha256"].update({"evaluate_heldout.py": "0" * 64})),
                ("selection moved to another run",          # entries[8] is A_haiku_c4_r3
                 lambda m: (m["entries"][8].update(selected=False), m["entries"][9].update(selected=True))),
                ("a second entry marked selected", lambda m: m["entries"][9].update(selected=True)),
                ("selection record changed",
                 lambda m: m["selection"].update(selected="B_haiku_c8_r3")),
                ("an entry removed", lambda m: m["entries"].pop()),
        ):
            m = json.loads(man_p.read_text())
            mutate(m)
            mp = tmp / f"bad_{label.replace(' ', '_')}.json"
            mp.write_text(json.dumps(m))
            o = tmp / f"out_{label.replace(' ', '_')}"
            rc = EH.run(mp, "validation", o)
            check(f"refused when {label} (exit 2, no output)", rc == 2 and not o.exists())

        print("HELD_OUT-mode refusals with tripwired held-out arrays")
        r = tripwire_run(man_p, tmp / "h1", {**ENV, "OPENROUTER_API_KEY": "dummy-not-a-key"})
        check("key set: refused, held-out data untouched",
              "RC 2" in r.stdout and "OPENROUTER_API_KEY" in r.stdout and "BOOM" not in r.stdout + r.stderr,
              r.stdout + r.stderr[-300:])
        existing = tmp / "h2"
        existing.mkdir()
        r = tripwire_run(man_p, existing, ENV)
        check("output directory exists: refused, held-out data untouched",
              "RC 2" in r.stdout and "already exists" in r.stdout and "BOOM" not in r.stdout + r.stderr,
              r.stdout + r.stderr[-300:])
        m = json.loads(man_p.read_text())
        m["git_dirty"] = [" M q3_v3/student.py"]
        dm = tmp / "dirty_manifest.json"
        dm.write_text(json.dumps(m))
        r = tripwire_run(dm, tmp / "h3", ENV)
        check("manifest built from a dirty tree: refused, held-out data untouched",
              "RC 2" in r.stdout and "dirty" in r.stdout and "BOOM" not in r.stdout + r.stderr,
              r.stdout + r.stderr[-300:])
        m["git_dirty"] = []
        cm = tmp / "clean_but_uncommitted.json"
        cm.write_text(json.dumps(m))
        r = tripwire_run(cm, tmp / "h4", ENV)
        check("manifest outside the repository: refused, held-out data untouched",
              "RC 2" in r.stdout and "not inside q3_v3" in r.stdout and "BOOM" not in r.stdout + r.stderr,
              r.stdout + r.stderr[-300:])
        r = subprocess.run([sys.executable, "evaluate_heldout.py", "--manifest", str(man_p)], cwd=HERE,
                           env=ENV, capture_output=True, text=True)
        check("CLI: held-out mode refuses any manifest but the committed one",
              r.returncode == 2 and "REFUSED" in r.stdout, r.stdout)
        hd_before = snapshot(HERE / "heldout") if (HERE / "heldout").exists() else None
        r = subprocess.run([sys.executable, "evaluate_heldout.py", "--manifest", str(man_p),
                            "--dry-run-validation", str(HERE / "heldout")], cwd=HERE, env=ENV,
                           capture_output=True, text=True)
        hd_after = snapshot(HERE / "heldout") if (HERE / "heldout").exists() else None
        check("CLI: dry run may not write the held-out output directory (left as it was)",
              r.returncode == 2 and "REFUSED" in r.stdout and hd_after == hd_before)

    # Lifecycle: before Gate C no held-out output may exist; after the one-shot
    # evaluation (326e3ac) exactly the committed heldout/ output exists, the
    # tests never wrote it, and the evaluator refuses a second run.
    hd = HERE / "heldout"
    found = sorted(p.relative_to(HERE).as_posix() for p in HERE.rglob("heldout_results.json"))
    if not real_heldout_before:
        check("before Gate C: no held-out output exists in the repository",
              not hd.exists() and not found, found)
    else:
        tracked = subprocess.run(["git", "ls-files", "heldout"], cwd=HERE, capture_output=True,
                                 text=True).stdout.split()
        dirty = subprocess.run(["git", "status", "--porcelain", "--", "heldout"], cwd=HERE,
                               capture_output=True, text=True).stdout.strip()
        check("after Gate C: only the committed one-shot output exists, unchanged",
              found == ["heldout/heldout_results.json"] and sorted(tracked) ==
              ["heldout/heldout_report.md", "heldout/heldout_results.json"] and not dirty,
              (found, tracked, dirty))
        try:
            EH.preflight(EH.MANIFEST, "HELD_OUT", EH.HELDOUT_DIR)
            locked = False
        except EH.Refused as exc:
            locked = "already exists" in str(exc)
        check("after Gate C: the evaluator refuses a second held-out run", locked)
    bad = [n for n, ok in RESULTS if not ok]
    print(f"\n{len(RESULTS) - len(bad)}/{len(RESULTS)} checks passed")
    for n in bad:
        print("  FAILED:", n)
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
