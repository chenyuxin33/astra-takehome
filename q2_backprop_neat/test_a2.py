"""Gate B tests for the A2 audit and analysis pipeline.

    python test_a2.py

1. audit_run.py recognises --inherit shuffled (rechecking every write-back
   without shuffle.py) and, with --expect-static-crash, classifies a static
   spawn-conflict crash with a complete failure record; tampered logs,
   mislabelled runs and other failures still fail.
   (The static-crash option belongs to audit_run.py and is kept tested;
   A2 itself has no static arms since amendment 1.)
2. analyze_a2.py (amendment 1) on synthetic 90-run fixtures with known
   effects: exactly 90 adaptive commands; the three paired contrasts match
   an independent recomputation; H1 / H2 are direct tests of
   H0: delta <= 0.02 (four synthetic cases around the threshold); H3 / H4
   stay pending_heldout; the interpretation table; a destructive AS - AB
   raises its caveat; a failed or missing cell is never imputed and makes
   its contrasts inconclusive; a generation-0 mismatch stops the analysis.
3. M1 on a real run equals a separately written computation.
4. The tests create no A2 run and no held-out result, and leave runs/a2_analysis.json unchanged.

Runs and fixtures go to a temporary directory; nothing is written under runs/.
"""

from __future__ import annotations

import contextlib
import copy
import csv
import gzip
import importlib
import io
import json
import os
import re
import shutil
import subprocess
import statistics
import sys
import tempfile
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import audit_run as A  # noqa: E402
import main as M  # noqa: E402

TMP = Path(tempfile.mkdtemp(prefix="a2chk_"))
results: list[bool] = []


def check(name, ok, detail=""):
    results.append(bool(ok))
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}" + (f" — {detail}" if detail else ""))
    return bool(ok)


def run(*argv, runs=TMP / "runs"):
    run_id = argv[argv.index("--run-id") + 1]
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        try:
            code = M.main([*argv, "--runs-dir", str(runs), "--quiet"])
        except Exception as e:                       # main writes failure.json, then re-raises
            code = f"raised {type(e).__name__}"
    return code, runs / run_id


def named(results_, prefix):
    return [r for r in results_ if r[0].startswith(prefix)]


def read_log(d):
    with gzip.open(d / "evaluations.jsonl.gz", "rt", encoding="utf-8") as fh:
        return [json.loads(l) for l in fh]


def write_log(d, ev):
    with gzip.GzipFile(d / "evaluations.jsonl.gz", "wb", mtime=0) as gz:
        gz.write("".join(json.dumps(e) + "\n" for e in ev).encode())


A2 = ["--steps", "200", "--refine-fraction", "0.05", "--lr", "0.1", "--seed", "900"]

# --------------------------------------------------------------------------
print("audit_run.py: shuffled runs and expected static crashes")
code, s_run = run("--dataset", "spiral", "--inherit", "shuffled", *A2, "--run-id", "S")
res = A.audit(s_run)
inh = named(res, "shuffled: inheritance")
check("audit recognises a shuffled run: inheritance (independent recheck), budget and champion pass",
      code == 0 and inh and inh[0][1] and all(r[1] for r in named(res, "spent"))
      and all(r[1] for r in named(res, "load_champion")), inh[0][2] if inh else "no check")

for label, tamper in (
        ("a permutation with a fixed point",
         lambda e: e["shuffle"].update(perm_weights=list(range(e["shuffle"]["n_weights"])))),
        ("theta_post not the permuted theta_used",
         lambda e: e.update(theta_post="0" * 64, theta_inherited="0" * 64)),
        ("theta_used values not matching their hash",
         lambda e: e["theta_used_values"].__setitem__(0, e["theta_used_values"][0] + 1e-9))):
    d = TMP / f"tampered_{len(list(TMP.glob('tampered_*')))}"
    shutil.copytree(s_run, d)
    ev = read_log(d)
    target = next(e for e in ev if e["refined"] and e["shuffle"]["n_weights"] >= 2)
    tamper(target)
    write_log(d, ev)
    r = named(A.audit(d), "shuffled: inheritance")
    check(f"tampered shuffled log ({label}) fails the audit", r and not r[0][1], r[0][2][:90] if r else "")

code, l_run = run("--dataset", "spiral", "--inherit", "lamarck", *A2, "--budget", "6000", "--run-id", "L")
d = TMP / "L_as_shuffled"
shutil.copytree(l_run, d)
args = json.loads((d / "args.json").read_text())
(d / "args.json").write_text(json.dumps({**args, "inherit": "shuffled"}))
r = named(A.audit(d), "shuffled: inheritance")
check("a lamarck run labelled shuffled fails the audit (no shuffle records)", r and not r[0][1],
      r[0][2][:90] if r else "")
r = named(A.audit(l_run), "lamarck: inheritance")
check("lamarck runs are audited as before", r and r[0][1])

crash_cfg = TMP / "crash.ini"
crash_cfg.write_text((HERE / "neat_config.ini").read_text().replace(
    "compatibility_threshold = 3.0", "compatibility_threshold = 0.3"))
code, c_run = run("--dataset", "spiral", "--inherit", "shuffled", *A2, "--speciation", "static",
                  "--config", str(crash_cfg), "--run-id", "S_crash")
plain = A.audit(c_run)
expect = A.audit(c_run, expect_static_crash=True)
check("static crash without --expect-static-crash fails the audit",
      code == "raised RuntimeError" and not plain[-1][1] and plain[-1][0] == "no failure.json")
check("static crash with --expect-static-crash: classified, no champion, spend <= 30,000 == log, "
      "partition unspawnable, inheritance invariant — all pass",
      len(expect) == 6 and all(r[1] for r in expect),
      "; ".join(f"{r[0][:40]}={r[1]}" for r in expect[1:]))
real_sw = M.shuffled_writeback
M.shuffled_writeback = lambda t, k, key: (np.asarray(t, float).copy(),
                                          {**real_sw(t, k, key)[1], "perm_weights": list(range(k)),
                                           "perm_biases": list(range(len(t) - k))})
try:
    code, b_run = run("--dataset", "spiral", "--inherit", "shuffled", *A2, "--speciation", "static",
                      "--budget", "3000", "--run-id", "S_broken_static")
finally:
    M.shuffled_writeback = real_sw
r = A.audit(b_run, expect_static_crash=True)
check("--expect-static-crash does not excuse any other failure (a static run that exits 6)",
      code == 6 and r[1][0].startswith("failure classified") and not r[1][1], r[1][2][:80])

# --------------------------------------------------------------------------
print("analyze_a2.py (amendment 1) on synthetic 90-run fixtures with known effects")
os.environ["Q2_RUNS"] = str(TMP / "unused")
import analyze_a2 as Z  # noqa: E402
Z = importlib.reload(Z)
REPO_RUNS = HERE / "runs"
STRAT_IX = {s: i for i, s in enumerate(Z.STRATS)}
DATASET_IX = {ds: i for i, ds in enumerate(Z.DATASETS)}
BASE = {"M1": {"lamarck": 0.80, "baldwin": 0.70, "shuffled": 0.705},
        "val": {"lamarck": 0.88, "baldwin": 0.84, "shuffled": 0.83},
        "cw": {"lamarck": 0.60, "baldwin": 0.30, "shuffled": 0.90},
        "T": {"lamarck": 5.0, "baldwin": 2.5, "shuffled": 6.0}}


def fake_run(root, strat, ds, seed, P, gen0_shift=0.0):
    d = root / Z.run_id(strat, ds, seed)
    d.mkdir(parents=True)
    Path(f"{d}.log").write_text("")
    rng = np.random.default_rng([seed, DATASET_IX[ds], STRAT_IX[strat]])
    seed_eff = (seed - 204.5) * 0.004                                   # shared across arms
    ev, prev, nid = [], [], 0
    for g in range(30):
        ids = prev[:2] + list(range(nid, nid + 6))
        nid += 6
        for j, gid in enumerate(ids):
            pre = (0.5 + 0.01 * j + 0.001 * (seed - 200) + gen0_shift if g == 0      # identical in all arms
                   else P["M1"][strat] + seed_eff + 0.01 * j + rng.normal(0, 0.005))
            e = {"generation": g, "genome_id": gid, "refined": j < 5, "steps": 200 if j < 5 else 0,
                 "genotype_hash_pre": f"{ds}{seed}{gid}", "theta_pre": f"p{gid}", "theta_used": f"u{gid}",
                 "conns": 2, "nodes": 1, "output_activation": "sigmoid", "fit_acc_pre": pre,
                 "fit_acc_post": pre + (0.05 if j < 5 else 0.0), "fit_loss_pre": 0.6,
                 "fit_loss_post": 0.5, "penalty": 0.0, "fitness": pre + (0.05 if j < 5 else 0.0),
                 # post-inheritance fields differ between arms and are not compared
                 "theta_post": f"{strat}{gid}", "genotype_hash_post": f"{strat}{gid}"}
            if strat == "shuffled":
                e.update(shuffle={"positions_moved": 3} if j < 5 else None,
                         theta_used_values=[0.1, 0.2, 0.3] if j < 5 else None,
                         fit_acc_inherited=pre - 0.1 if j < 5 else None)
            ev.append(e)
        prev = ids
    write_log(d, ev)
    with (d / "speciation.csv").open("w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["generation", "threshold", "species", "mean_abs_w", "conn_weight_mean",
                    "conn_disjoint_mean", "dist_mean"])
        for g in range(31):
            cw = P["cw"][strat] + rng.normal(0, 0.01)
            w.writerow([g, P["T"][strat] + rng.normal(0, 0.05), 11, 1.0, cw, 1.0, cw + 1.0])
    (d / "args.json").write_text(json.dumps({"seed": seed}))
    val = P["val"][strat] + seed_eff + rng.normal(0, 0.004)
    (d / "selection.json").write_text(json.dumps({"champion": {"val_acc": val, "conns": 2 + STRAT_IX[strat]}}))
    return d


def build(name, P=BASE):
    root = TMP / name
    for strat, ds, seed, _ in Z.all_ids():
        fake_run(root, strat, ds, seed, P)
    return root


def quiet(f, *a):
    with contextlib.redirect_stdout(io.StringIO()) as buf, contextlib.redirect_stderr(io.StringIO()):
        out = f(*a)
    return out, buf.getvalue()


def analyse_at(root):
    Z.RUNS = root
    (code_, status_, gen0_), _ = quiet(Z.check_results)
    metrics_ = Z.collect(status_)
    return code_, status_, gen0_, metrics_, Z.analyse(metrics_, status_)


# the command list (read from the real formal.sh). The pre-run checks (seed reuse, nothing exists yet)
# run against a copy of every pre-A2 run's args.json, so they mean the same before and after A2 ran.
PRE = TMP / "pre_a2_runs"
for f in REPO_RUNS.glob("*/args.json"):
    if not f.parent.name.startswith("a2_"):
        (PRE / f.parent.name).mkdir(parents=True)
        shutil.copy(f, PRE / f.parent.name / "args.json")
Z.RUNS = PRE
code, out = quiet(Z.check_commands)
Z.RUNS = REPO_RUNS
code_real, out_real = quiet(Z.check_commands)
real_a2 = sorted(p.name for p in REPO_RUNS.iterdir() if p.is_dir() and p.name.startswith("a2_"))
check("against the real runs/: either before A2 (nothing present, exit 0) or after it (exactly the 90 "
      "pre-registered runs present, so the pre-run check refuses)",
      (code_real == 0 and not real_a2) or (code_real == 1 and "already present: 90" in out_real
                                           and real_a2 == sorted(r[3] for r in Z.all_ids())),
      out_real.strip().splitlines()[-1])
A2_BEFORE = sorted(p.name for p in REPO_RUNS.iterdir() if p.name.startswith("a2_"))
HELD = [HERE / n for n in ("heldout_results.json", "heldout_failure.json", "heldout_report.json")]
HELD_BEFORE = [p.exists() for p in HELD]
ANALYSIS = REPO_RUNS / "a2_analysis.json"
ANALYSIS_BEFORE = ANALYSIS.read_bytes() if ANALYSIS.exists() else None
dry = subprocess.run(["bash", "formal.sh", "a2"], cwd=HERE, capture_output=True, text=True,
                     env={**os.environ, "DRY": "1"}).stdout
cmds = [l for l in dry.splitlines() if "main.py " in l]
ids = [l.split("--run-id ")[1].split()[0] for l in cmds]
check("formal.sh a2: exactly 90 commands, all adaptive AL / AB / AS run ids, 30 per arm, no static arm",
      code == 0 and len(cmds) == 90 and len(set(ids)) == 90
      and all(re.fullmatch(r"a2_adapt_(lamarck|baldwin|shuffled)_(xor|spiral|spiral3)_s20[0-9]", i) for i in ids)
      and all("--speciation adaptive" in l for l in cmds) and "static" not in dry
      and all(sum(f"_{s}_" in i for i in ids) == 30 for s in Z.STRATS), out.strip().splitlines()[0])

root = build("fixture_main")
code, status, gen0, metrics, res = analyse_at(root)
check("fixture: all 90 complete; generation 0 (pre-inheritance fields only) identical across AL, AB, AS",
      code == 0 and not gen0 and all(v == "ok" for v in status.values()))

m1 = {}
for k in metrics:
    ev = read_log(root / Z.run_id(*k))
    tops = []
    for g in range(15, 30):
        old = {e["genome_id"] for e in ev if e["generation"] == g - 1}
        tops.append(statistics.mean(sorted((e["fit_acc_pre"] for e in ev if e["generation"] == g
                                            and e["genome_id"] not in old), reverse=True)[:5]))
    m1[k] = statistics.mean(tops)
check("M1 equals a separate recomputation on all 90 fixture runs",
      all(abs(m1[k] - metrics[k]["M1"]) < 1e-12 for k in metrics))


def independent_delta(vals, a, b):
    per = [statistics.mean(vals[(a, ds, s)] - vals[(b, ds, s)] for s in Z.SEEDS) for ds in Z.DATASETS]
    return statistics.mean(per)


mech = {r["name"]: r for r in res["mechanism"]}
three = {(a, b): independent_delta(m1, a, b) for a, b in Z.CONTRASTS}
diag_m1 = {(a, b): Z.estimate("x", Z.pair_diffs(m1, a, b))["delta"] for a, b in Z.CONTRASTS}
check("the three paired contrasts AL-AB, AL-AS, AS-AB on M1 == independent recomputation "
      "(planted +0.10, +0.095, +0.005)",
      abs(mech["H1"]["delta"] - three[("lamarck", "baldwin")]) < 1e-12
      and abs(mech["H2"]["delta"] - three[("lamarck", "shuffled")]) < 1e-12
      and abs(res["as_minus_ab"]["M1"]["delta"] - three[("shuffled", "baldwin")]) < 1e-12
      and all(abs(diag_m1[c] - three[c]) < 1e-12 for c in three)
      and all(abs(three[c] - v) < 0.005 for c, v in ((("lamarck", "baldwin"), 0.10),
                                                      (("lamarck", "shuffled"), 0.095),
                                                      (("shuffled", "baldwin"), 0.005))),
      ", ".join(f"{Z.ARM[a]}-{Z.ARM[b]} {v:+.4f}" for (a, b), v in three.items()))
ps = sorted(r["p_one_sided"] for r in res["mechanism"])
check("H1 / H2: direct tests of H0: delta <= 0.02, Holm over the two, both supported",
      all(r["null"] == 0.02 for r in res["mechanism"])
      and sorted(r["p_holm"] for r in res["mechanism"]) == [min(1, 2 * ps[0]), max(min(1, 2 * ps[0]), ps[1])]
      and all(r["decision"] == "supported" for r in res["mechanism"]),
      ", ".join(f"{r['name']} p {r['p_one_sided']:.1e}" for r in res["mechanism"]))
blob_main = json.dumps(res)
check("before Gate C: H3, H4 and AS - AB on held-out are pending_heldout; the verdict is pending; "
      "no static arm or crash test anywhere in the results",
      all(r["decision"] == Z.PENDING for r in res["final"]) and res["as_minus_ab"]["heldout"] == Z.PENDING
      and res["verdict"].startswith("pending final performance") and "static" not in blob_main.lower()
      and "crash" not in blob_main.lower(), res["verdict"][:80])
check("no destructive caveat when AS is not below AB; the speciation caveat is always stated",
      not res["destructive_caveat_M1"] and not res["materially_worse_M1"]
      and any("speciation alternatives are not excluded" in n for n in res["notes"])
      and not any("destructive" in n for n in res["notes"]))
check("diagnostics reported for all three contrasts: homologous / total distance, threshold, species, "
      "champion connections, interim validation; manipulation strength and accuracy drop for AS",
      set(res["diagnostic_contrasts"]) == {"cw", "dist", "T", "species", "conns", "val"}
      and all(len(v) == 3 for v in res["diagnostic_contrasts"].values())
      and all(abs(v - 1.0) < 1e-12 for v in res["manipulation"]["moved_fraction"].values())
      and all(abs(v - 0.15) < 1e-9 for v in res["manipulation"]["acc_drop"].values()))


# direct delta-null tests on synthetic paired differences
def diffs_with(mean, sd, seed):
    r = np.random.default_rng(seed)
    out = {}
    for ds in Z.DATASETS:
        d = r.normal(0, sd, 10)
        out[ds] = d - d.mean() + mean
    return out


def decided(diffs, name):
    r = Z.estimate(name, diffs, null=0.02)
    clear = Z.estimate("clear", diffs_with(0.08, 0.02, 9), null=0.02)
    Z.holm([r, clear])
    return r, Z.decide(r, True)


cases = {}
for label, mean, sd in (("0 < delta < d", 0.01, 0.002), ("slightly above d, noisy", 0.024, 0.03),
                        ("clear effect above d", 0.08, 0.02), ("upper bound below d", -0.01, 0.01)):
    cases[label] = decided(diffs_with(mean, sd, 3), label)
vs_zero = Z.estimate("slightly above d, noisy", diffs_with(0.024, 0.03, 3), null=0.0)
check("delta in (0, d): not supported (falsified: CI upper < d)",
      cases["0 < delta < d"][1] == "falsified", f"CI {cases['0 < delta < d'][0]['ci']}")
check("point estimate slightly above d with insufficient evidence: inconclusive, although a test "
      "against 0 would reject (the old rule would have called it supported)",
      cases["slightly above d, noisy"][1] == "inconclusive" and vs_zero["p_one_sided"] < 0.05
      and cases["slightly above d, noisy"][0]["delta"] > 0.02,
      f"p(delta <= d) {cases['slightly above d, noisy'][0]['p_one_sided']:.3f}, p(delta <= 0) "
      f"{vs_zero['p_one_sided']:.4f}")
check("clear effect above d: supported", cases["clear effect above d"][1] == "supported",
      f"Holm p {cases['clear effect above d'][0]['p_holm']:.1e}")
check("upper confidence bound below d: falsified", cases["upper bound below d"][1] == "falsified",
      f"CI {cases['upper bound below d'][0]['ci']}")

# H3 / H4 at Gate C (synthetic held-out numbers, not data)
synthetic = {k: 0.80 + (0.06 if k[0] == "lamarck" else 0.0) + 0.002 * (k[2] - 204.5) for k in status}
final, as_ab_final = Z.final_family(synthetic, status)
check("final_family (Gate C only, here on synthetic numbers): the same direct delta-null tests, Holm over H3, H4",
      [r["name"] for r in final] == ["H3", "H4"] and all(r["decision"] == "supported" for r in final)
      and all(r["null"] == 0.02 for r in final) and abs(as_ab_final["delta"]) < 1e-12)

# the interpretation table
S, F, I, P_ = "supported", "falsified", "inconclusive", Z.PENDING
table = (({"H1": S, "H2": S, "H3": P_, "H4": P_}, (False, False), "pending final performance"),
         ({"H1": S, "H2": S, "H3": S, "H4": F}, (False, False), "A1 advantage not replicated"),
         ({"H1": S, "H2": S, "H3": S, "H4": S}, (False, False), "strongest support"),
         ({"H1": S, "H2": S, "H3": S, "H4": S}, (True, True), "adaptive alignment evidence with a destructive"),
         ({"H1": S, "H2": S, "H3": I, "H4": I}, (True, True), "adaptive alignment evidence with a destructive"),
         ({"H1": S, "H2": I, "H3": I, "H4": S}, (False, False), "write-back helps but"),
         ({"H1": I, "H2": S, "H3": I, "H4": I}, (False, False), "inconclusive"),
         ({"H1": S, "H2": S, "H3": I, "H4": I}, (False, False), "inconclusive"))
got = [Z.verdict(dec, flags, flags)[0] for dec, flags, _ in table]
check("interpretation table: pending / not replicated / strongest / destructive caveat / write-back helps / "
      "inconclusive", all(g.startswith(w) for g, (_, _, w) in zip(got, table)),
      "; ".join(g[:30] for g in got))

# a destructive shuffle
P_bad = {**BASE, "M1": {**BASE["M1"], "shuffled": 0.62}}
_, _, _, _, res_bad = analyse_at(build("fixture_destructive", P_bad))
check("AS below AB (destructive shuffle): caveat raised, 'materially worse' set, the note says AL - AS "
      "may overstate the benefit of alignment",
      res_bad["destructive_caveat_M1"] and res_bad["materially_worse_M1"]
      and res_bad["as_minus_ab"]["M1"]["delta"] < -0.05
      and any("destructive" in n and "overstate" in n for n in res_bad["notes"]),
      f"AS - AB {res_bad['as_minus_ab']['M1']['delta']:+.3f}")

# failure policy: never imputed, affected contrasts inconclusive, A2 not declared successful
root_f = build("fixture_failed")
victim = root_f / Z.run_id("lamarck", "spiral", 203)
(victim / "selection.json").unlink()
(victim / "failure.json").write_text(json.dumps({"exit_code": 9, "reason": "13 committed species before reproduce"}))
code_f, status_f, gen0_f, metrics_f, res_f = analyse_at(root_f)
mf = {r["name"]: r for r in res_f["mechanism"]}
check("an AL failure: --check-results exits non-zero; H1 and H2 inconclusive despite planted effects; "
      "complete-pair estimates kept with 9 spiral pairs; no value imputed; AS - AB unaffected",
      code_f == 1 and all(r["decision"].startswith("inconclusive (incomplete") for r in res_f["mechanism"])
      and mf["H1"]["n"]["spiral"] == 9 and mf["H1"]["delta"] > 0.05
      and set(metrics_f[("lamarck", "spiral", 203)]) == {"status"}
      and "sensitivity" not in json.dumps(res_f) and res_f["as_minus_ab"]["M1"]["complete"]
      and list(res_f["incomplete_cells"]) == [victim.name],
      f"{status_f[('lamarck', 'spiral', 203)][:40]}")
Z.RUNS = root_f
code_main, out_main = quiet(Z.main, [])
written = json.loads((root_f / "a2_analysis.json").read_text())
check("with a failed cell the full analysis runs, writes a2_status 'incomplete', and exits non-zero",
      code_main == 1 and written["a2_status"] == "incomplete" and "A2 INCOMPLETE" in out_main)
shutil.rmtree(root_f / Z.run_id("shuffled", "xor", 207))
code_m, status_m, _, _, res_m = analyse_at(root_f)
check("a missing AS run: reported missing, H2 (AL - AS) inconclusive, AS - AB marked incomplete",
      code_m == 1 and status_m[("shuffled", "xor", 207)] == "missing"
      and not res_m["as_minus_ab"]["M1"]["complete"]
      and next(r for r in res_m["mechanism"] if r["name"] == "H2")["decision"].startswith("inconclusive"))

# determinism, no overwrite, generation 0
Z.RUNS = root
code1, _ = quiet(Z.main, [])
blob = (root / "a2_analysis.json").read_text()
code2, _ = quiet(Z.main, [])
(root / "a2_analysis.json").write_text(blob.replace('"verdict"', '"verdict_x"', 1))
code3, _ = quiet(Z.main, [])
check("complete fixture: analysis exits 0, a2_status 'complete', identical bytes on rerun; a differing "
      "a2_analysis.json is never overwritten",
      code1 == code2 == 0 and json.loads(blob)["a2_status"] == "complete" and code3 == 1
      and "verdict_x" in (root / "a2_analysis.json").read_text())
shutil.rmtree(root / Z.run_id("shuffled", "spiral3", 205))
fake_run(root, "shuffled", "spiral3", 205, BASE, gen0_shift=0.01)
(root / "a2_analysis.json").unlink()
(c, _, g0), _ = quiet(Z.check_results)
c_main, _ = quiet(Z.main, [])
check("a generation-0 mismatch between arms -> non-zero, and no analysis is written",
      c == 1 and g0 == [("spiral3", 205)] and c_main == 1 and not (root / "a2_analysis.json").exists())

# --------------------------------------------------------------------------
print("M1 on a real run")
code, full = run("--dataset", "xor", "--inherit", "lamarck", *A2, "--run-id", "L_full")
ev = read_log(full)
seen_prev, tops = set(), []
for g in range(30):
    rows = [e for e in ev if e["generation"] == g]
    if 15 <= g <= 29:
        fresh = sorted((e["fit_acc_pre"] for e in rows if e["genome_id"] not in seen_prev), reverse=True)
        tops.append(sum(fresh[:5]) / 5)
    seen_prev = {e["genome_id"] for e in rows}
m = Z.run_metrics(full, "ok")
check("analyze_a2 M1 == a separately written computation on a real a200x05 run",
      code == 0 and abs(m["M1"] - sum(tops) / len(tops)) < 1e-12, f"M1 {m['M1']:.4f}")
check("real run: pair-mean distance is additive over components (compatible statistics)",
      m["dist_additive_err"] < 1e-9, f"max error {m['dist_additive_err']:.1e}")

print("isolation")
a2_after = sorted(p.name for p in REPO_RUNS.iterdir() if p.name.startswith("a2_"))
check("the tests created no A2 run, changed no A2 analysis, and created no held-out result file",
      a2_after == A2_BEFORE and [p.exists() for p in HELD] == HELD_BEFORE == [False, False, False]
      and (ANALYSIS.read_bytes() if ANALYSIS.exists() else None) == ANALYSIS_BEFORE,
      f"{len(a2_after)} a2_ entries before and after")

print(f"\n{sum(results)}/{len(results)} checks passed — scratch dir {TMP}")
sys.exit(0 if all(results) else 1)
