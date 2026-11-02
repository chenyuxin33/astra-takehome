"""Regression test for package_submission.sh's evaluation-log handling.

    python test_packaging.py

Builds a throwaway git repository in a temp directory with a copy of the
packaging script and small real Q2 runs:

    T   tracked, unchanged          -> left out loose, recoverable from repo.bundle
    M   tracked, then modified      -> copied loose, warning
    U   untracked                   -> copied loose, warning
    pilot1_a  ignored, manifest sha matches   -> left out, listed with its sha256
    pilot1_b  ignored, manifest sha differs   -> copied loose, warning

and packages it three times: normally, with `git bundle` failing (and with
only `git bundle verify` failing), and with a malformed committed manifest.

It also checks the per-question existence checks: the old `find | grep -q .`
predicate fails falsely under pipefail on a tree with thousands of matching
Q2 fitness_history.csv files (SIGPIPE), the `find -print -quit` predicate
does not; end to end, a present artifact gives no warning and a genuinely
missing one still does.
"""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import main as M  # noqa: E402
from champion_io import load_champion  # noqa: E402

TMP = Path(tempfile.mkdtemp(prefix="pkgchk_"))
FIX = TMP / "repo"
GIT = shutil.which("git")
results: list[bool] = []


def check(name, ok, detail=""):
    results.append(bool(ok))
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}" + (f" — {detail}" if detail else ""))


def git(*a, cwd=FIX):
    return subprocess.run([GIT, "-c", "user.name=t", "-c", "user.email=t@t", *a], cwd=cwd,
                          capture_output=True, text=True, check=True).stdout


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def make_run(run_id):
    with contextlib.redirect_stdout(io.StringIO()):
        code = M.main(["--dataset", "xor", "--inherit", "lamarck", "--steps", "10",
                       "--refine-fraction", "0.2", "--budget", "2000", "--seed", "1", "--quiet",
                       "--runs-dir", str(FIX / "q2_backprop_neat" / "runs"), "--run-id", run_id])
    assert code == 0, run_id


def package(path_prefix=None):
    """Run the fixture's packaging script; return (stdout, extracted dir, tarball)."""
    for old in FIX.glob("astra_submission_*.tar.gz"):
        old.unlink()
    env = dict(os.environ)
    if path_prefix:
        env["PATH"] = f"{path_prefix}:{env['PATH']}"
    out = subprocess.run(["bash", "package_submission.sh"], cwd=FIX, capture_output=True,
                         text=True, env=env)
    tar = next(FIX.glob("astra_submission_*.tar.gz"))
    dest = TMP / f"x_{len(list(TMP.glob('x_*')))}"
    with tarfile.open(tar) as t:
        t.extractall(dest, filter="data")
    return out.stdout + out.stderr, next(dest.iterdir()), tar


def shim(fail_on: str) -> Path:
    d = TMP / f"shim_{fail_on.replace(' ', '_')}"
    d.mkdir()
    (d / "git").write_text(f'#!/bin/sh\ncase "$*" in "{fail_on}"*) exit 1;; esac\nexec "{GIT}" "$@"\n')
    (d / "git").chmod(0o755)
    return d


# ---------------------------------------------------------------- fixture
FIX.mkdir()
git("init", "-q")
shutil.copy(HERE.parent / "package_submission.sh", FIX)
(FIX / "q2_backprop_neat").mkdir()
(FIX / "q2_backprop_neat" / "report.md").write_text("fixture report\n")
(FIX / "q3_v3").mkdir()                          # genuinely missing: report and run logs
(FIX / "q3_v3" / "README.md").write_text("readme is not a report\n")
for rid in ("T", "M", "U"):
    make_run(rid)
runs = FIX / "q2_backprop_neat" / "runs"
for name, body in (("pilot1_a", b'{"raw": "a"}\n'), ("pilot1_b", b'{"raw": "b"}\n')):
    (runs / name).mkdir()
    (runs / name / "evaluations.jsonl").write_bytes(body)
(FIX / ".gitignore").write_text("q2_backprop_neat/runs/pilot1_*/evaluations.jsonl\n")
manifest = runs / "pilot1_evaluations_manifest.json"
manifest.write_text(json.dumps({"files": {
    "pilot1_a": {"path": "runs/pilot1_a/evaluations.jsonl", "sha256": sha(runs / "pilot1_a/evaluations.jsonl")},
    "pilot1_b": {"path": "runs/pilot1_b/evaluations.jsonl", "sha256": "0" * 64}}}))
git("add", "-A")
git("rm", "-r", "-q", "--cached", "q2_backprop_neat/runs/U")
git("commit", "-q", "-m", "fixture")
t_log = runs / "T" / "evaluations.jsonl.gz"
t_bytes = t_log.read_bytes()
(runs / "M" / "evaluations.jsonl.gz").write_bytes((runs / "M" / "evaluations.jsonl.gz").read_bytes() + b"x")

LOG = "q2_backprop_neat/runs/{}/evaluations.jsonl{}"


def excluded_rows(stage):
    return [l.split("\t") for l in (stage / "package_excluded.txt").read_text().splitlines()
            if l and not l.startswith("#")]


# ---------------------------------------------------------------- normal case
print("verified bundle")
out, stage, tar = package()
rows = excluded_rows(stage)
check("existing artifacts give no warning (q2 report, q2 runs/*/fitness_history.csv)",
      "q2_backprop_neat: no report" not in out and "q2_backprop_neat: no runs/" not in out)
check("genuinely missing artifacts still warn (q3 report, run_log, token_log)",
      all(w in out for w in ("q3_v3: no report found", "q3_v3: no runs/*/run_log.jsonl",
                             "q3_v3: no runs/*/token_log.jsonl")))
check("bundle created and verified (no bundle warning)",
      "commits bundled" in out and "bundle verify failed" not in out and "git bundle failed" not in out)
want = {LOG.format("T", ".gz"): sha(t_log), LOG.format("pilot1_a", ""): sha(runs / "pilot1_a/evaluations.jsonl")}
check("package_excluded.txt lists exactly T and pilot1_a, with correct sha256, reason and recovery",
      {r[0]: r[1] for r in rows} == want and all(len(r) == 4 and r[2] and r[3] for r in rows)
      and any("repo.bundle" in r[3] for r in rows) and any("manifest" in r[3] for r in rows),
      f"{len(rows)} rows")
loose = {p.relative_to(stage).as_posix() for p in stage.rglob("*") if p.is_file()}
check("tracked-unchanged and manifest-matching logs are not copied loose",
      LOG.format("T", ".gz") not in loose and LOG.format("pilot1_a", "") not in loose)
check("modified, untracked and manifest-mismatching logs are copied loose, each with a warning",
      {LOG.format("M", ".gz"), LOG.format("U", ".gz"), LOG.format("pilot1_b", "")} <= loose
      and all(w in out for w in ("M/evaluations.jsonl.gz: modified",
                                 "U/evaluations.jsonl.gz: untracked",
                                 "pilot1_b/evaluations.jsonl: sha256 differs")))
clone = TMP / "clone"
subprocess.run([GIT, "clone", "-q", str(stage / "repo.bundle"), str(clone)], check=True)
check("the skipped tracked log is recovered byte-identical from repo.bundle",
      (clone / LOG.format("T", ".gz")).read_bytes() == t_bytes)
compact = ["fitness_history.csv", "budget.json", "speciation.csv", "args.json", "selection.json",
           "split.json", "run_meta.json", "hall_of_fame.csv", "champion.pkl",
           "champion_genotype.pkl", "champion_theta.npy", "neat_config.ini"]
missing = [f for f in compact if f"q2_backprop_neat/runs/T/{f}" not in loose]
check("compact run artifacts are copied loose", not missing, f"missing {missing}" if missing else
      f"{len(compact)} files")
try:
    load_champion(stage / "q2_backprop_neat" / "runs" / "T")
    check("load_champion verifies the staged compact run", True)
except Exception as e:
    check("load_champion verifies the staged compact run", False, str(e))
inv = [l.split("\t") for l in (stage / "package_inventory.txt").read_text().splitlines()
       if l and not l.startswith("#")]
inv_paths = {r[0] for r in inv}
with tarfile.open(tar) as t:
    names = [m.name for m in t.getmembers()]
    top = stage.name
    stray = [n for n in names if n != top and not n.startswith(top + "/")]
    members = {m.name.split("/", 1)[1] for m in t.getmembers() if m.isfile() and m.name.startswith(top + "/")}
check("no tar entry outside the package directory (e.g. macOS ._ metadata)", not stray, str(stray[:3]))
ok = inv_paths == members and all(
    r[2] == "(this file)" or (int(r[1]) == (stage / r[0]).stat().st_size and r[2] == sha(stage / r[0]))
    for r in inv)
check("package_inventory.txt == the tarball's files, with matching bytes and sha256",
      ok and {"repo.bundle", "git_log.txt", "package_excluded.txt", "package_inventory.txt"} <= inv_paths,
      f"{len(inv)} entries, {len(members)} tar members")

# ---------------------------------------------------------------- bundle failures
for fail_on, msg in (("bundle create", "git bundle failed"), ("bundle verify", "bundle verify failed")):
    print(f"{fail_on} fails")
    out, stage, _ = package(shim(fail_on))
    rows = excluded_rows(stage)
    loose = {p.relative_to(stage).as_posix() for p in stage.rglob("*") if p.is_file()}
    check(f"{fail_on} failing: warned, tracked log copied loose, nothing excluded on the bundle's behalf",
          msg in out and LOG.format("T", ".gz") in loose
          and not any("repo.bundle" in r[3] for r in rows)
          and "T/evaluations.jsonl.gz: bundle not verified" in out)

# ---------------------------------------------------------------- malformed manifest
print("malformed manifest")
manifest.write_text("{not json")
git("commit", "-q", "-am", "break manifest")
out, stage, _ = package()
loose = {p.relative_to(stage).as_posix() for p in stage.rglob("*") if p.is_file()}
check("malformed committed manifest: warned, both pilot logs copied loose",
      "unreadable manifest" in out and LOG.format("pilot1_a", "") in loose
      and LOG.format("pilot1_b", "") in loose
      and not any("manifest" in r[3] for r in excluded_rows(stage)))

# ---------------------------------------------------------------- existence predicates
print("existence predicate under pipefail")
bulk = TMP / "bulk" / "q2_backprop_neat"
for i in range(3000):                        # ~240 kB of find output, beyond a pipe buffer
    d = bulk / "runs" / f"run_with_a_long_name_to_fill_the_pipe_buffer_{i:05d}"
    d.mkdir(parents=True)
    (d / "fitness_history.csv").write_text("x\n")
OLD = ('set -o pipefail; if ! find "$1" -path "*/runs/*" -name fitness_history.csv 2>/dev/null '
       '| grep -q .; then echo MISSING; else echo FOUND; fi')
NEW = ('set -o pipefail; if [ -z "$(find "$1" -path "*/runs/*" -name fitness_history.csv '
       '-print -quit 2>/dev/null)" ]; then echo MISSING; else echo FOUND; fi')


def predicate(script, root, n=5):
    return [subprocess.run(["bash", "-c", script, "_", str(root)], capture_output=True,
                           text=True).stdout.strip() for _ in range(n)]


old = predicate(OLD, bulk)
new = predicate(NEW, bulk)
check("regression: old find | grep -q predicate reports MISSING although 3,000 files exist",
      "MISSING" in old, f"{old.count('MISSING')}/5 false failures")
check("find -print -quit predicate reports FOUND on the same tree, every time",
      new == ["FOUND"] * 5)
empty = TMP / "empty_q2"
empty.mkdir()
check("find -print -quit predicate reports MISSING when the file is absent",
      predicate(NEW, empty, 1) == ["MISSING"])

print(f"\n{sum(results)}/{len(results)} checks passed — scratch dir {TMP}")
sys.exit(0 if all(results) else 1)
