"""Tests for the Gate C pipeline, using synthetic held-out data only.

    python test_gatec.py

These tests never take the real held-out arrays: evaluate_heldout.load_heldout
(the only function that returns them) is replaced by a guard that fails the
test if called, and by a synthetic loader inside the blocks that need one.
(load_champion still goes through datasets.get_dataset, which generates the
whole dataset; splits.py discards the held-out part.)
Checks: the manifest (405 champions, hashes, frozen selections recomputed
two ways, determinism, no overwrite); evaluate_heldout refusals before any
held-out access (existing results or failure, uncommitted manifest,
tampered selection, changed code), verify-only, one load per dataset,
accuracies against an independent computation, write-once results, a
failure record on error; report_heldout tables against an independent
computation on synthetic results; and that no held-out file is created in
the repository.
"""

from __future__ import annotations

import contextlib
import io
import json
import shutil
import statistics
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import evaluate_heldout as E  # noqa: E402
import gatec_manifest as G  # noqa: E402
import main as M  # noqa: E402
import report_heldout as R  # noqa: E402
from champion_io import load_champion, run_config  # noqa: E402
from network import GenomeNetwork  # noqa: E402

TMP = Path(tempfile.mkdtemp(prefix="gatecchk_"))
results: list[bool] = []
EXISTS_KEYS = ("heldout_results_exists", "heldout_failure_exists", "heldout_report_exists")
REAL_FILES = [HERE / n for n in ("heldout_results.json", "heldout_failure.json", "heldout_report.json")]
before = [p.exists() for p in REAL_FILES]
before_bytes = [p.read_bytes() if p.exists() else None for p in REAL_FILES]


def check(name, ok, detail=""):
    results.append(bool(ok))
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}" + (f" — {detail}" if detail else ""))
    return bool(ok)


def forbidden(dataset):
    raise AssertionError(f"the real held-out split of {dataset} was requested")


E.load_heldout = forbidden

# --------------------------------------------------------------------------
print("manifest (validation artifacts only)")
m1 = G.build()
m2 = G.build()
check("405 formal champions (A1 135, A3 180, A2 90), each verified by load_champion; deterministic",
      m1["counts"] == {"a1": 135, "a3": 180, "a2": 90} and len(m1["runs"]) == 405 and G.dumps(m1) == G.dumps(m2))
check("every selection.json sha256 in the manifest == the file's, recomputed",
      all(G.sha(HERE / "runs" / rid / "selection.json") == r["selection_sha256"] for rid, r in m1["runs"].items()))
a3 = subprocess.run([sys.executable, "analyze_a3.py"], cwd=HERE, capture_output=True, text=True).stdout
parsed = {}
for line in a3.splitlines():
    parts = line.split()
    if "capped arm:" in line:
        parsed[parts[0]] = {"capped_arm": line.split("capped arm: ")[1].split()[0],
                            "best_single_le6": line.split("best single <= 6: ")[1].split()[0]}
        last = parts[0]
    elif "unconstrained:" in line:
        parsed[last]["unconstrained_best_single"] = line.split("best single: ")[1].split()[0]
check("frozen selections == analyze_a3.py output (an independent code path) == the 84ed696 values",
      parsed == G.FROZEN_A3 and {k: v for k, v in m1["selections"].items() if k != "a1_allocation"} == G.FROZEN_A3
      and m1["selections"]["a1_allocation"] == "a200x05", json.dumps(parsed)[:100])
ev = m1["heldout_access_evidence"]
ids = [r[0] for r in G.formal_runs()]
check("405 unique formal run ids; no held-out field in any run artifact; no held-out result, failure or "
      "report file; only datasets.py and evaluate_heldout.py name the held-out arrays (tests included)",
      len(ids) == len(set(ids)) == 405 and ev["run_artifacts_with_heldout_fields"] == 0
      and [ev[k] for k in EXISTS_KEYS] == [p.exists() for p in REAL_FILES]
      and ev["files_naming_heldout_arrays"] == ["datasets.py", "evaluate_heldout.py"]
      and {"evaluate_heldout.py", "report_heldout.py", "analyze_a2.py"} <= set(m1["code_sha256"]),
      str(ev["files_naming_heldout_arrays"]))
check("the manifest discloses the test-only access to the real held-out arrays, the scaffold's internal "
      "generation, and that nothing was computed on them",
      set(ev["disclosure"]) == {"test_only_overlap_check", "scaffold_generation", "influence"}
      and "d8354d1" in ev["disclosure"]["test_only_overlap_check"]
      and "No champion predictions" in ev["disclosure"]["influence"])
old_path = TMP / "old_manifest.json"
old_path.write_text(G.dumps({**m1, "heldout_access_evidence": {"old": True}}))
pre_eval = json.loads(G.dumps(m1))                     # the evidence as it was before held-out evaluation
pre_eval["heldout_access_evidence"].update({k: False for k in EXISTS_KEYS})
new = G.supersede_evidence(old_path, built=json.loads(G.dumps(pre_eval)))
fewer = json.loads(G.dumps(pre_eval))
fewer["runs"].pop(next(iter(fewer["runs"])))
refusals = []
for label, built in (("membership", fewer),
                     ("held-out already evaluated",
                      {**json.loads(G.dumps(pre_eval)),
                       "heldout_access_evidence": {**ev, "heldout_results_exists": True}})):
    try:
        with contextlib.redirect_stderr(io.StringIO()):
            G.supersede_evidence(old_path, built=built)
        refusals.append(False)
    except SystemExit:
        refusals.append(True)
check("--supersede-evidence replaces only the evidence (recording the old sha256); it refuses if membership "
      "would change or held-out was already evaluated",
      new["supersedes"]["manifest_sha256"] == G.sha(old_path) and new["runs"] == m1["runs"]
      and new["selections"] == m1["selections"] and all(refusals), str(refusals))
exists = TMP / "exists.json"
exists.write_text("{}")
G.MANIFEST, real_manifest = exists, G.MANIFEST
with contextlib.redirect_stderr(io.StringIO()):
    code = G.main([])
G.MANIFEST = real_manifest
check("gatec_manifest.py never overwrites an existing manifest (exit 2)", code == 2 and exists.read_text() == "{}")

# --------------------------------------------------------------------------
print("evaluate_heldout.py on small temporary runs, synthetic held-out data")
runs = TMP / "runs"
for rid, ds, strat in (("hx", "xor", "lamarck"), ("hs", "spiral", "baldwin")):
    with contextlib.redirect_stdout(io.StringIO()):
        assert M.main(["--dataset", ds, "--inherit", strat, "--steps", "10", "--refine-fraction", "0.2",
                       "--budget", "2000", "--seed", "901", "--quiet", "--runs-dir", str(runs),
                       "--run-id", rid]) == 0
fixture = [("hx", "a1", "xor", "lamarck", 901, "0", None, "a50x20"),
           ("hs", "a1", "spiral", "baldwin", 901, "0", None, "a50x20")]
man_path = TMP / "manifest.json"
man_path.write_text(G.dumps(G.build(runs_dir=runs, run_list=fixture)))
rng = np.random.default_rng(5)
SYNTH = {ds: (rng.normal(0, 1, (150, 2)), (rng.random(150) < 0.5).astype(float)) for ds in ("xor", "spiral")}
SYNTH_TRAIN = {ds: rng.normal(10, 1, (350, 2)) for ds in ("xor", "spiral")}      # disjoint from SYNTH
calls = []


def synthetic(dataset):
    calls.append(dataset)
    return (SYNTH_TRAIN[dataset], *SYNTH[dataset])


def evaluate(argv=(), **kw):
    args = dict(manifest_path=man_path, results=TMP / "res.json", failure=TMP / "fail.json", runs_dir=runs,
                committed=lambda p: True)
    args.update(kw)
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()) as err:
        code = E.main(list(argv), **args)
    return code, err.getvalue()


E.load_heldout = synthetic
code, _ = evaluate(["--verify-only"])
check("--verify-only: every check passes and no held-out data is loaded",
      code == 0 and calls == [] and not (TMP / "res.json").exists())
code, _ = evaluate(committed=lambda p: False)
check("an uncommitted / modified manifest is refused before any held-out access (exit 2)",
      code == 2 and calls == [])
check("manifest_committed is False for a file git does not track", not E.manifest_committed(man_path))
bad_runs = TMP / "bad_runs"
shutil.copytree(runs, bad_runs)
sel = json.loads((bad_runs / "hs" / "selection.json").read_text())
sel["champion"]["val_acc"] += 0.01
(bad_runs / "hs" / "selection.json").write_text(json.dumps(sel))
code, err = evaluate(runs_dir=bad_runs)
check("a tampered selection.json is refused before any held-out access (exit 2)",
      code == 2 and calls == [] and "selection.json differs" in err, err.strip()[:80])
bad_code = TMP / "bad_code"
bad_code.mkdir()
for f in G.CODE:
    shutil.copy(HERE / f, bad_code / f)
(bad_code / "refine.py").write_text((bad_code / "refine.py").read_text() + "\n# changed\n")
code, err = evaluate(code_dir=bad_code)
check("code that differs from the manifest is refused before any held-out access (exit 2)",
      code == 2 and calls == [] and "refine.py" in err, err.strip()[:80])

code, _ = evaluate()
res = json.loads((TMP / "res.json").read_text())
indep = {}
for rid, ds in (("hx", "xor"), ("hs", "spiral")):
    genome, _, _ = load_champion(runs / rid)
    X, y = SYNTH[ds]
    indep[rid] = float((GenomeNetwork(genome, run_config(runs / rid)).predict(X) == y).mean())
check("evaluation: each dataset loaded exactly once; accuracies == an independent computation; results "
      "carry the manifest sha256", code == 0 and sorted(calls) == ["spiral", "xor"]
      and all(res["runs"][k]["heldout_acc"] == v for k, v in indep.items())
      and res["manifest_sha256"] == G.sha(man_path), str(indep))
blob = (TMP / "res.json").read_bytes()
n_calls = len(calls)
code, err = evaluate()
check("a second evaluation is refused (exit 2); results unchanged; no held-out access",
      code == 2 and (TMP / "res.json").read_bytes() == blob and len(calls) == n_calls, err.strip()[:70])


def broken(dataset):
    raise ValueError("simulated failure after load")


E.load_heldout = broken
code, _ = evaluate(results=TMP / "res2.json", failure=TMP / "fail2.json")
E.load_heldout = synthetic
code2, err2 = evaluate(results=TMP / "res2.json", failure=TMP / "fail2.json")
check("an error during evaluation writes heldout_failure.json, no results; a later attempt is refused",
      code == 1 and (TMP / "fail2.json").exists() and not (TMP / "res2.json").exists() and code2 == 2,
      err2.strip()[:70])
predictions = []
real_predict = GenomeNetwork.predict


def counting_predict(self, X):
    predictions.append(len(X))
    return real_predict(self, X)


GenomeNetwork.predict = counting_predict
for tag, label, loader in (
        ("overlap", "a held-out point that is also in the train split",
         lambda ds: (np.vstack([SYNTH_TRAIN[ds], SYNTH[ds][0][:1]]), *SYNTH[ds])),
        ("size", "a held-out size different from the manifest's",
         lambda ds: (SYNTH_TRAIN[ds], SYNTH[ds][0][:149], SYNTH[ds][1][:149]))):
    E.load_heldout = loader
    code, err = evaluate(results=TMP / f"res_{tag}.json", failure=TMP / f"fail_{tag}.json")
    fail = json.loads((TMP / f"fail_{tag}.json").read_text()) if (TMP / f"fail_{tag}.json").exists() else {}
    check(f"data check ({label}): exit 1, failure record, no results, and no champion prediction made",
          code == 1 and "DataCheckFailed" in fail.get("error", "") and not (TMP / f"res_{tag}.json").exists()
          and not any(n in (149, 150) for n in predictions),
          f"held-out-sized predictions {sum(n in (149, 150) for n in predictions)} (verification's own fit / "
          f"validation predictions: {sorted(set(predictions))} rows); " + fail.get("error", "")[:60])
GenomeNetwork.predict = real_predict
E.load_heldout = forbidden

# --------------------------------------------------------------------------
print("report_heldout.py on synthetic results for the real manifest")
man_copy = TMP / "real_manifest.json"
man_copy.write_text(G.dumps(m1))
srng = np.random.default_rng(11)
synth_runs = {}
for rid, r in m1["runs"].items():
    correct = int(srng.integers(90, 150))
    synth_runs[rid] = {"dataset": r["dataset"], "correct": correct, "n": 150, "heldout_acc": correct / 150}
synth = {"status": "complete", "manifest_sha256": G.sha(man_copy), "runs": synth_runs, "data": {}}
(TMP / "synth_results.json").write_text(json.dumps(synth))
out = TMP / "report.json"
with contextlib.redirect_stdout(io.StringIO()):
    code = R.main([], manifest_path=man_copy, results=TMP / "synth_results.json", out=out)
t = json.loads(out.read_text())
acc = {k: v["heldout_acc"] for k, v in synth_runs.items()}
ids = [f"a1_a50x20_baldwin_spiral_s{k}" for k in range(5)]
le6 = G.FROZEN_A3["spiral3"]["best_single_le6"]
unc = G.FROZEN_A3["spiral3"]["unconstrained_best_single"]
check("tables == independent computation (T2 arm mean / sd, T5 single difference, T1 single = frozen)",
      code == 0 and abs(t["T2"]["spiral"]["a50x20_baldwin"]["mean"] - statistics.mean(acc[i] for i in ids)) < 1e-12
      and abs(t["T2"]["spiral"]["a50x20_baldwin"]["sd"] - statistics.stdev(acc[i] for i in ids)) < 1e-12
      and abs(t["T5"]["spiral3"]["single_difference"] - (acc[le6] - acc[unc])) < 1e-12
      and t["T1"]["xor"]["single"]["run"] == G.FROZEN_A3["xor"]["unconstrained_best_single"])
check("T3: H3 / H4 decided by the pre-registered final family (no longer pending); H1 / H2 read from the "
      "frozen A2 analysis", [r["name"] for r in t["T3"]["final"]] == ["H3", "H4"]
      and all(r["decision"] != "pending_heldout" and r["null"] == 0.02 for r in t["T3"]["final"])
      and t["T3"]["mechanism_frozen"] == {"H1": "supported", "H2": "supported"}
      and not t["T3"]["verdict"].startswith("pending"), t["T3"]["verdict"][:70])
p_wil = R.wilson(120, 150)
# by hand: p 0.8, z 1.96, n 150: centre (0.8 + z^2/300) / (1 + z^2/150) = 0.79251,
# half 1.96 sqrt(0.16/150 + z^2/90000) / (1 + z^2/150) = 0.06365
check("Wilson 95% interval: 120/150 -> [0.7289, 0.8562] (hand calculation)",
      abs(p_wil[0] - 0.72886) < 5e-5 and abs(p_wil[1] - 0.85616) < 5e-5,
      str([round(x, 4) for x in p_wil]))
wrong = dict(synth, manifest_sha256="0" * 64)
(TMP / "wrong.json").write_text(json.dumps(wrong))
with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
    c_wrong = R.main([], manifest_path=man_copy, results=TMP / "wrong.json", out=TMP / "r2.json")
    c_none = R.main([], manifest_path=man_copy, results=TMP / "none.json", out=TMP / "r3.json")
check("results from another manifest are rejected (1); no results file -> exit 2", c_wrong == 1 and c_none == 2)

# --------------------------------------------------------------------------
print("isolation")
check("the tests created, changed or removed no held-out result, failure or report file in the repository",
      [p.exists() for p in REAL_FILES] == before
      and all(p.read_bytes() == b for p, b in zip(REAL_FILES, before_bytes) if p.exists()))

print(f"\n{sum(results)}/{len(results)} checks passed — scratch dir {TMP}")
sys.exit(0 if all(results) else 1)
