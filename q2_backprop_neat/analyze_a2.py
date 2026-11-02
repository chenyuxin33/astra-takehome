"""Gate A2 mechanism experiment (amendment 1): checks and the pre-registered analysis.

    python analyze_a2.py --check-commands   # before running: the 90 commands
    python analyze_a2.py --check-results    # after running: completeness, generation 0
    python analyze_a2.py                    # the pre-registered tables and decisions

Validation and fit data only, read from each run's own artifacts; held-out
is never read here. Every metric, window, threshold, test and random seed
below is fixed before the runs (A2_PREREGISTRATION.md, amendment 1); any
other analysis of A2 is exploratory. Exits non-zero unless all 90 runs
completed and generation 0 agrees across arms.

Arms (a2_adapt_<strategy>_<dataset>_s<seed>): adaptive speciation with
lamarck (AL), baldwin (AB) or shuffled (AS) inheritance; datasets xor /
spiral / spiral3; seeds 200-209; a200x05, lr 0.1, lam 0. The run is the
experimental unit; (dataset, seed) pairs runs across arms.

Run metrics (generations 15-29 = WINDOW):
  M1  per generation, the mean of the 5 highest unrefined fit accuracies
      among genomes not evaluated in the previous generation (new offspring;
      elites excluded); averaged over WINDOW
  diagnostics over the speciation.csv rows of WINDOW: conn_weight_mean
      (pair-mean homologous-weight component), dist_mean (pair-mean total),
      committed threshold, committed species count; champion connections;
      AS only: share of refined parameter positions moved, and fit accuracy
      of theta_used minus fit accuracy of the theta written back
  val champion validation accuracy (interim, descriptive only)

Contrast A - B on a metric: per-dataset mean of the paired (same dataset
and seed) differences, then the mean of the three dataset means (delta).
95% CI: percentile bootstrap resampling seeds within each dataset, 10,000
draws. A confirmatory hypothesis "delta > d" is tested directly against
H0: delta <= d by a one-sided paired sign-flip test of the differences
minus d (100,000 draws). Generator per contrast:
SeedSequence([20261102, crc32(contrast name)]). Holm within each family.
Decision: supported if the Holm-adjusted p < 0.05; falsified if the CI
upper bound < d; otherwise inconclusive. A contrast with any missing or
failed cell in either of its arms is inconclusive (its complete-pair
estimate is reported, descriptively, with its pair count); nothing is
imputed.

H3 / H4 (held-out accuracy) are decided only at Gate C, by final_family()
on the frozen champions' held-out accuracies; until then they are
pending_heldout.
"""

from __future__ import annotations

import csv
import gzip
import json
import os
import shlex
import statistics
import subprocess
import sys
import zlib
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
RUNS = Path(os.environ.get("Q2_RUNS", HERE / "runs"))   # override for testing only

STRATS = ("lamarck", "baldwin", "shuffled")
ARM = {"lamarck": "AL", "baldwin": "AB", "shuffled": "AS"}
DATASETS = ("xor", "spiral", "spiral3")
SEEDS = range(200, 210)
WINDOW = range(15, 30)
TOP = 5
BOOT, FLIPS, BASE_SEED = 10_000, 100_000, 20261102
ALPHA = 0.05
PENDING = "pending_heldout"
GEN0 = ("generation", "genome_id", "refined", "steps", "genotype_hash_pre", "theta_pre", "theta_used",
        "conns", "nodes", "output_activation", "fit_acc_pre", "fit_acc_post", "fit_loss_pre",
        "fit_loss_post", "penalty", "fitness")

MECHANISM = (("H1", "M1", "lamarck", "baldwin", 0.02),     # aligned write-back raises inherited performance
             ("H2", "M1", "lamarck", "shuffled", 0.02))    # ... and needs the correct mapping
FINAL = (("H3", "heldout", "lamarck", "shuffled", 0.02),
         ("H4", "heldout", "lamarck", "baldwin", 0.02))
SECONDARY_TESTS = (("P3a", "cw", "lamarck", "baldwin", 0.05),   # write-back inflates homologous distance
                   ("P4a", "T", "lamarck", "baldwin", 0.25))    # the adaptive threshold responds
CONTRASTS = (("lamarck", "baldwin"), ("lamarck", "shuffled"), ("shuffled", "baldwin"))
DIAGNOSTICS = ("cw", "dist", "T", "species", "conns")


def run_id(strat, ds, seed):
    return f"a2_adapt_{strat}_{ds}_s{seed}"


def all_ids():
    return [(strat, ds, seed, run_id(strat, ds, seed)) for ds in DATASETS for seed in SEEDS for strat in STRATS]


def evaluations(d):
    with gzip.open(d / "evaluations.jsonl.gz", "rt", encoding="utf-8") as fh:
        return [json.loads(l) for l in fh]


def speciation_rows(d):
    with (d / "speciation.csv").open() as fh:
        return list(csv.DictReader(fh))


# ------------------------------------------------------------------ checks
def check_commands() -> int:
    import main as M
    dry = subprocess.run(["bash", "formal.sh", "a2"], cwd=HERE, capture_output=True, text=True,
                         env={**os.environ, "DRY": "1"}).stdout.splitlines()
    cmds = [vars(M.parse_args(shlex.split(l.split("main.py ", 1)[1]))) for l in dry if "main.py " in l]
    want = {r[3] for r in all_ids()}
    got = [c["run_id"] for c in cmds]
    bad = []
    for c in cmds:
        strat, ds, seed = c["inherit"], c["dataset"], c["seed"]
        ref = json.loads((RUNS / f"a1_a200x05_{'lamarck' if strat == 'shuffled' else strat}_{ds}_s0"
                          / "args.json").read_text())
        allowed = {"run_id", "seed", "inherit", "quiet"}
        diff = sorted(k for k in c if k not in allowed and _norm(c[k]) != _norm(ref.get(k)))
        if diff or c["speciation"] != "adaptive" or c["run_id"] != run_id(strat, ds, seed):
            bad.append((c["run_id"], diff))
    used = {json.loads(f.read_text())["seed"] for f in RUNS.glob("*/args.json")
            if not f.parent.name.startswith("a2_")}
    exist = [i for i in want if (RUNS / i).exists() or (RUNS / f"{i}.log").exists()]
    per_arm = {s: sum(c["inherit"] == s for c in cmds) for s in STRATS}
    static = [c["run_id"] for c in cmds if c["speciation"] != "adaptive" or "static" in c["run_id"]]
    print(f"{len(cmds)} A2 commands; per arm {per_arm}; non-adaptive or static: {static or 'none'}")
    print(f"commands == the 90 pre-registered adaptive run ids: {sorted(got) == sorted(want) and len(got) == 90}")
    print(f"differences from the A1 a200x05 arguments beyond run id / seed / inherit: {bad or 'none'}")
    print(f"seeds 200-209 used by an earlier run: {sorted(used & set(SEEDS)) or 'none'}")
    print(f"A2 run directories or logs already present: {len(exist)}")
    ok = (sorted(got) == sorted(want) and len(got) == 90 and set(per_arm.values()) == {30}
          and not static and not bad and not used & set(SEEDS) and not exist)
    return 0 if ok else 1


def _norm(v):
    return list(v) if isinstance(v, tuple) else v


def classify(d):
    """ok | missing | failed: exit <code>: <reason>."""
    if not (d / "args.json").exists() or not Path(f"{d}.log").exists():
        return "missing"
    if (d / "failure.json").exists():
        fail = json.loads((d / "failure.json").read_text())
        return f"failed: exit {fail.get('exit_code')}: {fail.get('reason', '')[:80]}"
    return "ok" if (d / "selection.json").exists() else "missing"


def gen0_mismatches(status):
    bad = []
    for ds in DATASETS:
        for seed in SEEDS:
            rows = []
            for strat in STRATS:
                d = RUNS / run_id(strat, ds, seed)
                if status[(strat, ds, seed)] != "missing" and (d / "evaluations.jsonl.gz").exists():
                    rows.append(tuple(tuple(e[f] for f in GEN0) for e in evaluations(d) if e["generation"] == 0))
            if len(set(rows)) > 1 or any(len(r) == 0 for r in rows):
                bad.append((ds, seed))
    return bad


def check_results(quiet=False):
    """(exit code, status, generation-0 mismatches). Exit 0 only if all 90
    runs completed and generation 0 agrees across arms."""
    status = {(s, ds, seed): classify(RUNS / rid) for s, ds, seed, rid in all_ids()}
    gen0 = gen0_mismatches(status)
    not_ok = {k: v for k, v in status.items() if v != "ok"}
    if not quiet:
        print(f"run status: {sum(v == 'ok' for v in status.values())}/90 completed, "
              f"{sum(v.startswith('failed') for v in status.values())} failed, "
              f"{sum(v == 'missing' for v in status.values())} missing")
        for k, v in sorted(not_ok.items()):
            print(f"  {run_id(*k)}: {v}  -> contrasts involving {ARM[k[0]]} are inconclusive; "
                  f"kept as is, no rerun without approval")
        print(f"generation 0 identical across AL, AB and AS for every (dataset, seed): {not gen0}"
              + (f" — differs for {gen0}" if gen0 else ""))
        if not_ok:
            print("A2 INCOMPLETE under the failure policy (A2_PREREGISTRATION.md)")
    return (1 if not_ok or gen0 else 0), status, gen0


# ------------------------------------------------------------------ metrics
def run_metrics(d, state) -> dict:
    out = {"status": state}
    if state != "ok":
        return out
    ev, rows = evaluations(d), speciation_rows(d)
    by_gen = {}
    for e in ev:
        by_gen.setdefault(e["generation"], []).append(e)
    prev, top = set(), []
    for g in sorted(by_gen):
        if g in WINDOW:
            new = sorted((e["fit_acc_pre"] for e in by_gen[g] if e["genome_id"] not in prev), reverse=True)
            top.append(statistics.mean(new[:TOP]))
        prev = {e["genome_id"] for e in by_gen[g]}
    win = [r for r in rows if int(r["generation"]) in WINDOW]
    sel = json.loads((d / "selection.json").read_text())["champion"]
    out.update(M1=statistics.mean(top),
               cw=statistics.mean(float(r["conn_weight_mean"]) for r in win),
               dist=statistics.mean(float(r["dist_mean"]) for r in win),
               T=statistics.mean(float(r["threshold"]) for r in win),
               species=statistics.mean(int(r["species"]) for r in win),
               conns=sel["conns"], val=sel["val_acc"])
    comps = [c for c in rows[0] if c.endswith("_mean") and c != "dist_mean"]
    out["dist_additive_err"] = max(abs(float(r["dist_mean"]) - sum(float(r[c]) for c in comps)) for r in rows)
    refined = [e for e in ev if e["refined"]]
    if refined and "shuffle" in refined[0]:
        out["moved_fraction"] = (sum(e["shuffle"]["positions_moved"] for e in refined)
                                 / max(1, sum(len(e["theta_used_values"]) for e in refined)))
        out["acc_drop"] = statistics.mean(e["fit_acc_post"] - e["fit_acc_inherited"] for e in refined)
    return out


def collect(status) -> dict:
    return {k: run_metrics(RUNS / run_id(*k), v) for k, v in status.items()}


# ------------------------------------------------------------------ statistics
def pair_diffs(values, a, b):
    """dataset -> differences A - B over complete pairs; values: (strat, ds, seed) -> float | None."""
    return {ds: np.array([values[(a, ds, s)] - values[(b, ds, s)] for s in SEEDS
                          if values.get((a, ds, s)) is not None and values.get((b, ds, s)) is not None],
                         dtype=float) for ds in DATASETS}


def estimate(name, diffs, null=None):
    """delta and 95% bootstrap CI; with null = d, also the one-sided sign-flip
    p-value of H0: delta <= d (computed on the differences minus d)."""
    n = {ds: len(diffs[ds]) for ds in DATASETS}
    present = [ds for ds in DATASETS if n[ds]]
    if not present:
        return {"name": name, "delta": None, "ci": None, "p_one_sided": 1.0, "n": n, "per_dataset": {}}
    rng = np.random.default_rng(np.random.SeedSequence([BASE_SEED, zlib.crc32(name.encode())]))
    delta = float(np.mean([diffs[ds].mean() for ds in present]))
    boots, per = [], {}
    for ds in present:
        d = diffs[ds]
        bm = d[rng.integers(0, len(d), size=(BOOT, len(d)))].mean(axis=1)
        boots.append(bm)
        per[ds] = {"delta": float(d.mean()), "n": len(d), "positive": int(np.sum(d > 0)),
                   "negative": int(np.sum(d < 0)),
                   "ci": [float(np.quantile(bm, 0.025)), float(np.quantile(bm, 0.975))]}
    boot = np.mean(boots, axis=0)
    out = {"name": name, "delta": delta, "ci": [float(np.quantile(boot, 0.025)), float(np.quantile(boot, 0.975))],
           "n": n, "per_dataset": per}
    if null is not None:
        shifted = {ds: diffs[ds] - null for ds in present}
        obs = float(np.mean([shifted[ds].mean() for ds in present]))
        flips = np.mean([(shifted[ds] * rng.choice([-1.0, 1.0], size=(FLIPS, len(shifted[ds])))).mean(axis=1)
                         for ds in present], axis=0)
        out["null"] = null
        out["p_one_sided"] = float((1 + np.sum(flips >= obs - 1e-12)) / (1 + FLIPS))
    return out


def holm(rs):
    order = sorted(range(len(rs)), key=lambda i: rs[i]["p_one_sided"])
    running = 0.0
    for rank, i in enumerate(order):
        running = max(running, min(1.0, (len(rs) - rank) * rs[i]["p_one_sided"]))
        rs[i]["p_holm"] = running
    return rs


def decide(r, complete):
    if not complete:
        return "inconclusive (incomplete: a cell is missing or failed)"
    if r["delta"] is None:
        return "inconclusive"
    if r["p_holm"] < ALPHA:
        return "supported"
    if r["ci"][1] < r["null"]:
        return "falsified"
    return "inconclusive"


def complete_arms(status):
    return {s: all(status[(s, ds, seed)] == "ok" for ds in DATASETS for seed in SEEDS) for s in STRATS}


def family(spec, values, complete):
    """A Holm family of direct delta-null tests. values: metric -> (strat, ds, seed) -> float."""
    rs = holm([{**estimate(h, pair_diffs(values[m], a, b), null=d), "metric": m, "a": a, "b": b}
               for h, m, a, b, d in spec])
    for r in rs:
        r["complete"] = complete[r["a"]] and complete[r["b"]]
        r["decision"] = decide(r, r["complete"])
    return rs


def destructive(r, delta_min=0.02):
    """AS - AB result -> (caveat: point estimate below 0, materially worse:
    estimate <= -0.02 or the CI upper bound < 0)."""
    if r is None or r["delta"] is None:
        return False, False
    return r["delta"] < 0, r["delta"] <= -delta_min or r["ci"][1] < 0


def final_family(heldout, status):
    """H3 / H4 and AS - AB on held-out accuracy. Called only at Gate C with
    heldout: (strat, ds, seed) -> held-out accuracy of the frozen champion."""
    res = family(FINAL, {"heldout": heldout}, complete_arms(status))
    as_ab = estimate("AS-AB heldout", pair_diffs(heldout, "shuffled", "baldwin"))
    return res, as_ab


def verdict(dec, flags_m1, flags_final=None):
    """The pre-registered interpretation table. dec: hypothesis -> decision
    (H3 / H4 = pending_heldout before Gate C); flags: (caveat, materially worse)."""
    sup = {h: v == "supported" for h, v in dec.items()}
    caveat = flags_m1[0] or bool(flags_final and flags_final[0])
    worse = flags_m1[1] or bool(flags_final and flags_final[1])
    if dec["H3"] == PENDING or dec["H4"] == PENDING:
        v = (f"pending final performance: mechanism family available (H1 {dec['H1']}, H2 {dec['H2']}); "
             f"H3 / H4 await Gate C")
    elif dec["H4"] == "falsified":
        v = "A1 advantage not replicated (H4 falsified)"
    elif all(sup[h] for h in ("H1", "H2", "H3", "H4")) and not worse:
        v = "strongest support for aligned accumulation"
    elif sup["H1"] and sup["H2"] and worse:
        v = ("adaptive alignment evidence with a destructive-control caveat: AS is materially worse than AB, "
             "so AL - AS may partly reflect damage caused by shuffling")
    elif (sup["H1"] or sup["H4"]) and not sup["H2"] and not sup["H3"]:
        v = "write-back helps but the parameter-to-gene mapping is not demonstrated"
    else:
        v = "inconclusive"
    notes = []
    if caveat:
        notes.append("AS performs worse than AB: the shuffle is destructive and AL - AS may overstate the "
                     "benefit of alignment")
    notes.append("speciation alternatives are not excluded: shuffled inheritance may alter genome distances "
                 "and downstream selection even under adaptive speciation (see the diagnostics)")
    return v, notes


# ------------------------------------------------------------------ analysis
def analyse(metrics, status) -> dict:
    bad_add = [run_id(*k) for k, m in metrics.items() if m.get("dist_additive_err", 0) > 1e-9]
    if bad_add:
        raise SystemExit(f"dist_mean != sum of component means in {bad_add[:3]}")
    complete = complete_arms(status)
    values = {m: {k: v.get(m) for k, v in metrics.items()}
              for m in ("M1", "val", "moved_fraction", "acc_drop", *DIAGNOSTICS)}
    out = {"window": [WINDOW.start, WINDOW.stop - 1], "seeds": list(SEEDS),
           "incomplete_cells": {run_id(*k): v for k, v in status.items() if v != "ok"},
           "complete_arms": complete}
    out["mechanism"] = family(MECHANISM, values, complete)
    out["final"] = [{"name": h, "metric": m, "a": a, "b": b, "null": d, "decision": PENDING}
                    for h, m, a, b, d in FINAL]
    as_ab = estimate("AS-AB M1", pair_diffs(values["M1"], "shuffled", "baldwin"))
    as_ab["complete"] = complete["shuffled"] and complete["baldwin"]
    out["as_minus_ab"] = {"M1": as_ab, "heldout": PENDING}
    out["secondary_tests"] = family(SECONDARY_TESTS, values, complete)
    out["diagnostic_contrasts"] = {
        m: [estimate(f"{ARM[a]}-{ARM[b]} {m}", pair_diffs(values[m], a, b)) | {"a": a, "b": b}
            for a, b in CONTRASTS] for m in (*DIAGNOSTICS, "val")}
    out["manipulation"] = {}
    for x in ("moved_fraction", "acc_drop"):
        per = {}
        for ds in DATASETS:
            v = [values[x][("shuffled", ds, s)] for s in SEEDS if values[x].get(("shuffled", ds, s)) is not None]
            per[ds] = statistics.mean(v) if v else None
        out["manipulation"][x] = per
    flags = destructive(as_ab)
    out["destructive_caveat_M1"], out["materially_worse_M1"] = flags
    dec = {r["name"]: r["decision"] for r in out["mechanism"]} | {r["name"]: r["decision"] for r in out["final"]}
    out["verdict"], out["notes"] = verdict(dec, flags)
    return out


def fmt(r):
    if r.get("delta") is None:
        return "no complete pairs"
    return (f"delta {r['delta']:+.4f}  95% CI [{r['ci'][0]:+.4f}, {r['ci'][1]:+.4f}]"
            + (f"  p(H0: delta <= {r['null']}) {r['p_one_sided']:.4f}" if "null" in r else "")
            + (f"  Holm {r['p_holm']:.4f}" if "p_holm" in r else "")
            + "  per dataset " + ", ".join(f"{ds} {v['delta']:+.3f} ({v['positive']}+/{v['negative']}-, n {v['n']})"
                                           for ds, v in r["per_dataset"].items()))


def ms(v):
    v = [x for x in v if x is not None]
    if not v:
        return "-"
    return f"{statistics.mean(v):.3f} ± {statistics.stdev(v):.3f}" if len(v) > 1 else f"{v[0]:.3f}"


def print_report(metrics, res):
    print("per arm, mean ± sd over complete runs (seeds 200-209; generations 15-29 unless noted)\n")
    for ds in DATASETS:
        for strat in STRATS:
            ok = [metrics[(strat, ds, s)] for s in SEEDS if metrics[(strat, ds, s)]["status"] == "ok"]
            print(f"  {ds:7} {ARM[strat]} complete {len(ok):2}/10 | M1 {ms([m['M1'] for m in ok])} | "
                  f"cw {ms([m['cw'] for m in ok])} | dist {ms([m['dist'] for m in ok])} | "
                  f"T {ms([m['T'] for m in ok])} | species {ms([m['species'] for m in ok])} | "
                  f"conns {ms([m['conns'] for m in ok])} | val (interim) {ms([m['val'] for m in ok])}")
    print("\nmechanism family (Holm over H1, H2; H0: delta <= 0.02)")
    for r in res["mechanism"]:
        print(f"  {r['name']} M1 {ARM[r['a']]} - {ARM[r['b']]}: {r['decision']}\n      {fmt(r)}")
    print("\nfinal-performance family (Holm over H3, H4; held-out accuracy; Gate C only)")
    for r in res["final"]:
        print(f"  {r['name']} {ARM[r['a']]} - {ARM[r['b']]}: {r['decision']}")
    print(f"\nsecondary: AS - AB on M1{'' if res['as_minus_ab']['M1']['complete'] else ' (incomplete)'}: "
          f"{fmt(res['as_minus_ab']['M1'])}; on held-out: {res['as_minus_ab']['heldout']}")
    print("secondary tests (Holm over P3a, P4a; not part of the verdict)")
    for r in res["secondary_tests"]:
        print(f"  {r['name']} {r['metric']} {ARM[r['a']]} - {ARM[r['b']]}: {r['decision']}\n      {fmt(r)}")
    print("\ndiagnostic paired contrasts (estimates only; 'val' is interim validation and cannot decide H3 / H4)")
    for m, rs in res["diagnostic_contrasts"].items():
        for r in rs:
            print(f"  {r['name']}: {fmt(r)}")
    man = res["manipulation"]
    print("\nshuffle manipulation (AS): positions moved "
          + ", ".join(f"{ds} {v:.1%}" for ds, v in man["moved_fraction"].items() if v is not None)
          + "; fit accuracy before - after shuffled write-back "
          + ", ".join(f"{ds} {v:+.3f}" for ds, v in man["acc_drop"].items() if v is not None))
    if res["incomplete_cells"]:
        print(f"\nincomplete cells (failure policy): {res['incomplete_cells']}")
    print(f"\nverdict (pre-registered table): {res['verdict']}")
    for n in res["notes"]:
        print(f"  note: {n}")


def main(argv) -> int:
    if "--check-commands" in argv:
        return check_commands()
    code, status, gen0 = check_results(quiet="--check-results" not in argv)
    if "--check-results" in argv:
        return code
    if gen0:
        check_results()
        print("generation 0 differs between arms — infrastructure failure, no analysis")
        return 1
    metrics = collect(status)
    res = analyse(metrics, status)
    print_report(metrics, res)
    out = RUNS / "a2_analysis.json"
    blob = json.dumps({"a2_status": "complete" if code == 0 else "incomplete", "results": res,
                       "status": {run_id(*k): v for k, v in status.items()},
                       "metrics": {run_id(*k): m for k, m in metrics.items()}}, indent=1, sort_keys=True)
    if out.exists() and out.read_text() != blob:
        print(f"{out} exists with different content — not overwritten", file=sys.stderr)
        return 1
    out.write_text(blob)
    print(f"wrote {out}" + ("" if code == 0 else " — A2 INCOMPLETE (failure policy); exit 1"))
    return code


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
