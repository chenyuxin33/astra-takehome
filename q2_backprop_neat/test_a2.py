"""Gate B tests for the A2 audit and analysis pipeline.

    python test_a2.py

1. audit_run.py recognises --inherit shuffled (rechecking every write-back
   without shuffle.py) and, with --expect-static-crash, classifies a static
   spawn-conflict crash with a complete failure record; tampered logs,
   mislabelled runs and other failures still fail.
2. analyze_a2.py on a synthetic 180-run fixture with known effects: the
   deltas, Holm adjustment, decisions, crash tests, survivor-conditioned
   static pairs and verdict match an independent recomputation; missing
   runs, unexpected failures and a generation-0 mismatch exit non-zero.
3. M1 on a real run equals a separately written computation.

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
import shutil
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
print("analyze_a2.py on a synthetic fixture with known effects")
FIX = TMP / "fixture_runs"
os.environ["Q2_RUNS"] = str(FIX)
import analyze_a2 as Z  # noqa: E402
Z = importlib.reload(Z)

LEVEL = {"lamarck": 0.80, "baldwin": 0.70, "shuffled": 0.70}       # M1 (top-5 new offspring)
VAL = {"lamarck": 0.88, "baldwin": 0.84, "shuffled": 0.83}          # M5
CW = {"lamarck": 0.60, "baldwin": 0.30, "shuffled": 0.90}           # conn_weight component
T = {"lamarck": 5.0, "baldwin": 2.5, "shuffled": 6.0}               # adaptive threshold
CRASH = {("lamarck", "spiral"): range(200, 205), ("shuffled", "spiral"): range(200, 208)}


def fake_run(tag, strat, ds, seed, crash_at=None, gen0_shift=0.0):
    d = FIX / Z.run_id(tag, strat, ds, seed)
    d.mkdir(parents=True)
    Path(f"{d}.log").write_text("")
    rng = np.random.default_rng([seed, DATASET_IX[ds], STRAT_IX[strat], tag == "static"])
    seed_eff = (seed - 204.5) * 0.004                                   # shared across arms
    ev, prev, nid = [], [], 0
    gens = range(crash_at + 1) if crash_at is not None else range(30)
    for g in gens:
        ids = prev[:2] + list(range(nid, nid + 6))
        nid += 6
        for j, gid in enumerate(ids):
            if g == 0:                                                  # identical in all arms
                pre = 0.5 + 0.01 * j + 0.001 * (seed - 200) + gen0_shift
            else:
                pre = LEVEL[strat] + seed_eff + 0.01 * j + rng.normal(0, 0.005)
            e = {"generation": g, "genome_id": gid, "refined": j < 5, "steps": 200 if j < 5 else 0,
                 "genotype_hash_pre": f"{ds}{seed}{gid}", "theta_pre": f"p{gid}", "theta_used": f"u{gid}",
                 "conns": 2, "nodes": 1, "output_activation": "sigmoid", "fit_acc_pre": pre,
                 "fit_acc_post": pre + (0.05 if j < 5 else 0.0), "fit_loss_pre": 0.6,
                 "fit_loss_post": 0.5, "penalty": 0.0, "fitness": pre + (0.05 if j < 5 else 0.0)}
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
        for g in range(len(gens) + (0 if crash_at is not None else 1)):
            t = 3.0 if tag == "static" else T[strat] + rng.normal(0, 0.05)
            cw = CW[strat] + rng.normal(0, 0.01)
            w.writerow([g, t, 60 if crash_at is not None and g == crash_at else 10, 1.0, cw, 1.0, cw + 1.0])
    (d / "args.json").write_text(json.dumps({"seed": seed}))
    if crash_at is not None:
        (d / "failure.json").write_text(json.dumps({"exit_code": 1, "reason": Z.STATIC_CRASH + " 100 ..."}))
    else:
        val = VAL[strat] + seed_eff + rng.normal(0, 0.004)
        (d / "selection.json").write_text(json.dumps({"champion": {"val_acc": val, "conns": 2}}))
    return d


DATASET_IX = {ds: i for i, ds in enumerate(Z.DATASETS)}
STRAT_IX = {s: i for i, s in enumerate(Z.STRATS)}
for tag, strat, ds, seed, _ in Z.all_ids():
    crash = 12 if tag == "static" and seed in CRASH.get((strat, ds), ()) else None
    fake_run(tag, strat, ds, seed, crash_at=crash)


def quiet(f, *a):
    with contextlib.redirect_stdout(io.StringIO()) as buf:
        out = f(*a)
    return out, buf.getvalue()


(code, status), _ = quiet(Z.check_results)
check("fixture: check_results passes; 13 static crashes classified", code == 0
      and sum(v == "static_crash" for v in status.values()) == 13, str(code))
metrics = Z.collect(status)
res = Z.analyse(metrics, status)


def independent_delta(metric, a, b, tag="adapt"):
    per = []
    for ds in Z.DATASETS:
        d = [metrics[(tag, a, ds, s)][metric] - metrics[(tag, b, ds, s)][metric] for s in Z.SEEDS
             if metrics[(tag, a, ds, s)].get(metric) is not None and metrics[(tag, b, ds, s)].get(metric) is not None]
        if d:
            per.append(sum(d) / len(d))
    return sum(per) / len(per)


# M1 recomputed from the fixture's own construction: the window mean of the top 5 new offspring
m1 = {}
for k, m in metrics.items():
    if m["status"] == "ok":
        ev = read_log(FIX / Z.run_id(*k))
        tops = []
        for g in range(15, 30):
            gen = [e for e in ev if e["generation"] == g]
            old = {e["genome_id"] for e in ev if e["generation"] == g - 1}
            tops.append(statistics.mean(sorted((e["fit_acc_pre"] for e in gen if e["genome_id"] not in old),
                                               reverse=True)[:5]))
        m1[k] = statistics.mean(tops)
check("M1 equals a separate recomputation on all 167 complete fixture runs",
      len(m1) == 167 and all(abs(m1[k] - metrics[k]["M1"]) < 1e-12 for k in m1))
f1 = {r["name"]: r for r in res["family1"]}
want = {"H1": independent_delta("M1", "lamarck", "baldwin"), "H2": independent_delta("M1", "lamarck", "shuffled"),
        "H3": independent_delta("M5", "lamarck", "shuffled"), "H4": independent_delta("M5", "lamarck", "baldwin")}
check("family 1 deltas == independent paired recomputation; effects near the planted 0.10 / 0.10 / 0.05 / 0.04",
      all(abs(f1[h]["delta"] - want[h]) < 1e-12 for h in want)
      and all(abs(want[h] - v) < 0.01 for h, v in (("H1", 0.10), ("H2", 0.10), ("H3", 0.05), ("H4", 0.04))),
      ", ".join(f"{h} {want[h]:+.4f}" for h in want))
ps = sorted(r["p_one_sided"] for r in res["family1"])
holm = [max(min(1, (4 - i) * ps[i]) for i in range(j + 1)) for j in range(4)]
check("Holm-adjusted p == step-down recomputation; planted effects all 'supported'",
      sorted(r["p_holm"] for r in res["family1"]) == holm
      and all(r["decision"] == "supported" for r in res["family1"]),
      ", ".join(f"{r['name']} p {r['p_one_sided']:.1e}" for r in res["family1"]))
f2 = {r["name"]: r for r in res["family2"]}
check("crash tests: SL-only discordant pairs 5 (p 1/32), SS-only 3 (p 1/8); P3a, P4a supported",
      (f2["P4b_1"]["a_only"], f2["P4b_1"]["b_only"], f2["P4b_1"]["p_one_sided"]) == (5, 0, 1 / 32)
      and (f2["P4b_2"]["a_only"], f2["P4b_2"]["b_only"], f2["P4b_2"]["p_one_sided"]) == (3, 0, 1 / 8)
      and f2["P3a"]["decision"] == f2["P4a"]["decision"] == "supported",
      f"P4b_1 {f2['P4b_1']['decision']}, P4b_2 {f2['P4b_2']['decision']}")
st = next(r for r in res["static_survivor_conditioned"] if r["metric"] == "M5" and r["b"] == "shuffled")
check("static secondary uses complete pairs only (spiral SL/SS: 2 of 10) and the verdict follows the rule",
      st["n"] == {"xor": 10, "spiral": 2, "spiral3": 10}
      and res["verdict"].startswith("alignment supported in the adaptive regime only"), res["verdict"])
check("manipulation strength read from the logs: all positions moved, fit-accuracy drop 0.05 + 0.10 as planted",
      abs(res["manipulation"]["moved_fraction"] - 1.0) < 1e-12
      and all(abs(v - 0.15) < 1e-9 for v in res["manipulation"]["acc_drop"].values()),
      str(res["manipulation"]))

# a falsifying fixture: no alignment effect on validation
null = copy.deepcopy(metrics)
for k in null:
    if k[1] == "shuffled" and null[k].get("M5") is not None:
        null[k]["M5"] = null[(k[0], "lamarck", k[2], k[3])]["M5"] if null[(k[0], "lamarck", k[2], k[3])].get("M5") \
            is not None else null[k]["M5"]
r_null = Z.analyse(null, status)
h3 = next(r for r in r_null["family1"] if r["name"] == "H3")
check("no planted alignment effect on validation -> H3 'falsified', verdict 'rejected'",
      h3["decision"] == "falsified" and r_null["verdict"].startswith("alignment hypothesis rejected"),
      f"delta {h3['delta']:+.4f}, CI {h3['ci']}")

code, out = quiet(Z.main, [])
blob = (FIX / "a2_analysis.json").read_text()
code2, _ = quiet(Z.main, [])
(FIX / "a2_analysis.json").write_text(blob.replace('"verdict"', '"verdict_x"', 1))
with contextlib.redirect_stderr(io.StringIO()):
    code3, _ = quiet(Z.main, [])
check("analysis is deterministic (rerun writes identical bytes); a differing a2_analysis.json is never overwritten",
      code == 0 and code2 == 0 and code3 == 1 and "verdict_x" in (FIX / "a2_analysis.json").read_text())
(FIX / "a2_analysis.json").write_text(blob)

# fail-loud paths
def broken(label, mutate, restore):
    mutate()
    (c, st_), _ = quiet(Z.check_results)
    restore()
    return c


victim = FIX / Z.run_id("adapt", "lamarck", "xor", 203)
moved = TMP / "moved_away"
check("a missing run -> check_results exits non-zero",
      broken("missing", lambda: shutil.move(victim, moved), lambda: shutil.move(moved, victim)) == 1)
sel = (victim / "selection.json").read_bytes()


def to_failure(code_, reason):
    (victim / "selection.json").unlink()
    (victim / "failure.json").write_text(json.dumps({"exit_code": code_, "reason": reason}))


def restore_ok():
    (victim / "failure.json").unlink()
    (victim / "selection.json").write_bytes(sel)


check("an adaptive run failing with exit 1 -> unexpected, non-zero",
      broken("adaptive exit 1", lambda: to_failure(1, Z.STATIC_CRASH), restore_ok) == 1)
svictim = FIX / Z.run_id("static", "baldwin", "xor", 203)
ssel = (svictim / "selection.json").read_bytes()
(svictim / "selection.json").unlink()
(svictim / "failure.json").write_text(json.dumps({"exit_code": 6, "reason": "shuffled: broken"}))
(c, _), _ = quiet(Z.check_results)
(svictim / "failure.json").unlink()
(svictim / "selection.json").write_bytes(ssel)
check("a static run failing for any reason but the spawn conflict -> unexpected, non-zero", c == 1)
to_failure(9, "9 committed species before reproduce")
(c, st9), _ = quiet(Z.check_results)
r9 = Z.analyse(Z.collect(st9), st9)
restore_ok()
check("an adaptive exit 9 is an outcome: classified, reported, and the failed-as-worst sensitivity is added",
      c == 0 and st9[("adapt", "lamarck", "xor", 203)] == "adaptive_band"
      and r9["adaptive_failures"] == [victim.name] and len(r9["sensitivity_failed_adaptive_as_worst"]) == 2)
shutil.rmtree(FIX / Z.run_id("static", "shuffled", "spiral3", 205))
fake_run("static", "shuffled", "spiral3", 205, gen0_shift=0.01)
(c, _), out = quiet(Z.check_results)
check("a generation-0 mismatch between arms -> non-zero", c == 1, out.strip().splitlines()[-1][:90])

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
m = Z.run_metrics(full, "adapt", "ok")
check("analyze_a2 M1 == a separately written computation on a real a200x05 run",
      code == 0 and abs(m["M1"] - sum(tops) / len(tops)) < 1e-12, f"M1 {m['M1']:.4f}")
check("real run: pair-mean distance is additive over components (compatible statistics)",
      m["dist_additive_err"] < 1e-9, f"max error {m['dist_additive_err']:.1e}")

print(f"\n{sum(results)}/{len(results)} checks passed — scratch dir {TMP}")
sys.exit(0 if all(results) else 1)
