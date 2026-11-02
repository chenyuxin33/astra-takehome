"""Gate A2 mechanism experiment: checks and the pre-registered analysis.

    python analyze_a2.py --check-commands   # before running: the 180 commands
    python analyze_a2.py --check-results    # after running: completeness, failures, generation 0
    python analyze_a2.py                    # the pre-registered tables and decisions

Validation and fit data only, read from each run's own artifacts; held-out
is never read. Every metric, window, threshold, test and random seed below
is fixed before the runs (A2_PREREGISTRATION.md); anything else reported
from A2 is exploratory. Exits non-zero if a check fails, a run is missing,
or a failure is not an expected static-speciation crash.

Arms (a2_<regime>_<strategy>_<dataset>_s<seed>): regime adapt | static,
strategy lamarck | baldwin | shuffled, datasets xor / spiral / spiral3,
seeds 200-209, all at a200x05, lr 0.1, lam 0. The run is the experimental
unit; (dataset, seed) pairs runs across arms.

Run metrics (generations 15-29 = WINDOW):
  M1  per generation, the mean of the 5 highest unrefined fit accuracies
      among genomes not evaluated in the previous generation (new offspring;
      elites excluded); averaged over WINDOW
  M3  speciation.csv rows of WINDOW: mean of conn_weight_mean (pair-mean
      homologous-weight component) and of dist_mean (pair-mean total)
  M4  adaptive: mean committed threshold over WINDOW; static: crashed,
      crash generation, maximum species
  M5  champion validation accuracy (selection.json)

Contrast A - B on metric M in one regime: per-dataset mean of the paired
(same dataset and seed) differences over complete pairs, then the mean of
the three dataset means (delta). 95% CI: percentile bootstrap resampling
seeds within each dataset, 10,000 draws. p: one-sided paired sign-flip test
of delta, 100,000 draws. Generator per contrast:
SeedSequence([20261102, crc32(contrast name)]). Holm within each family.
Decision: supported if Holm p < 0.05 and delta >= its threshold; falsified
if the CI upper bound < the threshold; otherwise inconclusive.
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
from math import comb
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
RUNS = Path(os.environ.get("Q2_RUNS", HERE / "runs"))   # override for testing only

REGIMES = {"adapt": "adaptive", "static": "static"}
STRATS = ("lamarck", "baldwin", "shuffled")
DATASETS = ("xor", "spiral", "spiral3")
SEEDS = range(200, 210)
WINDOW = range(15, 30)
TOP = 5
BOOT, FLIPS, BASE_SEED = 10_000, 100_000, 20261102
ALPHA = 0.05
STATIC_CRASH = "RuntimeError: Configuration conflict: population size"
GEN0 = ("generation", "genome_id", "refined", "steps", "genotype_hash_pre", "theta_pre", "theta_used",
        "conns", "nodes", "output_activation", "fit_acc_pre", "fit_acc_post", "fit_loss_pre",
        "fit_loss_post", "penalty", "fitness")

# family 1 (confirmatory, adaptive regime) and family 2 (mechanism / confounds)
FAMILY1 = (("H1", "M1", "lamarck", "baldwin", 0.02),
           ("H2", "M1", "lamarck", "shuffled", 0.02),
           ("H3", "M5", "lamarck", "shuffled", 0.02),
           ("H4", "M5", "lamarck", "baldwin", 0.02))
FAMILY2 = (("P3a", "M3_cw", "lamarck", "baldwin", 0.05),
           ("P4a", "M4_T", "lamarck", "baldwin", 0.25))
CRASH_TESTS = (("P4b_1", "lamarck", "baldwin"),       # SL crashes more often than SB
               ("P4b_2", "shuffled", "lamarck"))      # SS crashes more often than SL
TWO_SIDED = (("P3b_cw", "M3_cw", "shuffled", "lamarck", "adapt"),
             ("P3b_dist", "M3_dist", "shuffled", "lamarck", "adapt"),
             ("P3b_cw_static", "M3_cw", "shuffled", "lamarck", "static"),
             ("P3b_dist_static", "M3_dist", "shuffled", "lamarck", "static"),
             ("P4a_shuffled", "M4_T", "shuffled", "lamarck", "adapt"))
STATIC_SECONDARY = (("M1", "lamarck", "baldwin"), ("M1", "lamarck", "shuffled"),
                    ("M5", "lamarck", "baldwin"), ("M5", "lamarck", "shuffled"))


def run_id(tag, strat, ds, seed):
    return f"a2_{tag}_{strat}_{ds}_s{seed}"


def all_ids():
    return [(tag, strat, ds, seed, run_id(tag, strat, ds, seed))
            for ds in DATASETS for seed in SEEDS for tag in REGIMES for strat in STRATS]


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
    want = {r[4] for r in all_ids()}
    got = [c["run_id"] for c in cmds]
    bad = []
    for c in cmds:
        tag, strat, ds, seed = c["run_id"].split("_")[1], c["inherit"], c["dataset"], c["seed"]
        ref = json.loads((RUNS / f"a1_a200x05_{'lamarck' if strat == 'shuffled' else strat}_{ds}_s0"
                          / "args.json").read_text())
        allowed = {"run_id", "seed", "inherit", "speciation", "quiet"}
        diff = sorted(k for k in c if k not in allowed and _norm(c[k]) != _norm(ref.get(k)))
        if diff or c["speciation"] != REGIMES.get(tag) or c["run_id"] != run_id(tag, strat, ds, seed):
            bad.append((c["run_id"], diff))
    used = set()
    for f in RUNS.glob("*/args.json"):
        if not f.parent.name.startswith("a2_"):
            used.add(json.loads(f.read_text())["seed"])
    exist = [i for i in want if (RUNS / i).exists() or (RUNS / f"{i}.log").exists()]
    per_arm = {(t, s): sum(1 for c in cmds if c["run_id"].startswith(f"a2_{t}_{s}_")) for t in REGIMES
               for s in STRATS}
    print(f"{len(cmds)} A2 commands; per arm {sorted(set(per_arm.values()))}")
    print(f"commands == the 180 pre-registered run ids: {sorted(got) == sorted(want) and len(got) == 180}")
    print(f"differences from the A1 a200x05 arguments beyond run id / seed / inherit / speciation: "
          f"{bad or 'none'}")
    print(f"seeds 200-209 used by an earlier run: {sorted(used & set(SEEDS)) or 'none'}")
    print(f"A2 run directories or logs already present: {len(exist)}")
    ok = (sorted(got) == sorted(want) and len(got) == 180 and set(per_arm.values()) == {30}
          and not bad and not used & set(SEEDS) and not exist)
    return 0 if ok else 1


def _norm(v):
    return list(v) if isinstance(v, tuple) else v


def classify(d, tag):
    """ok | static_crash | adaptive_band | missing | unexpected:<reason>."""
    if not (d / "args.json").exists() or not Path(f"{d}.log").exists():
        return "missing"
    if (d / "selection.json").exists() and not (d / "failure.json").exists():
        return "ok"
    if not (d / "failure.json").exists():
        return "missing"
    fail = json.loads((d / "failure.json").read_text())
    if (tag == "static" and fail.get("exit_code") == 1 and fail.get("reason", "").startswith(STATIC_CRASH)
            and not (d / "selection.json").exists()):
        return "static_crash"
    if tag == "adapt" and fail.get("exit_code") == 9:
        return "adaptive_band"
    return f"unexpected: exit {fail.get('exit_code')}: {fail.get('reason', '')[:80]}"


def check_results(quiet=False) -> tuple[int, dict]:
    status = {}
    for tag, strat, ds, seed, rid in all_ids():
        status[(tag, strat, ds, seed)] = classify(RUNS / rid, tag)
    counts = {}
    for k, v in status.items():
        counts[v if not v.startswith("unexpected") else "unexpected"] = \
            counts.get(v if not v.startswith("unexpected") else "unexpected", 0) + 1
    gen0_bad = []
    for ds in DATASETS:
        for seed in SEEDS:
            rows = []
            for tag in REGIMES:
                for strat in STRATS:
                    d = RUNS / run_id(tag, strat, ds, seed)
                    if status[(tag, strat, ds, seed)] != "missing" and (d / "evaluations.jsonl.gz").exists():
                        rows.append(tuple(tuple(e[f] for f in GEN0) for e in evaluations(d)
                                          if e["generation"] == 0))
            if len(set(rows)) > 1 or any(len(r) == 0 for r in rows):
                gen0_bad.append((ds, seed))
    if not quiet:
        print(f"run status: {counts}")
        for k, v in sorted(status.items()):
            if v not in ("ok", "static_crash"):
                print(f"  {run_id(*k)}: {v}")
        print(f"generation 0 identical across the six arms of every (dataset, seed): {not gen0_bad}"
              + (f" — differs for {gen0_bad}" if gen0_bad else ""))
    bad = any(v == "missing" or v.startswith("unexpected") for v in status.values()) or gen0_bad
    return (1 if bad else 0), status


# ------------------------------------------------------------------ metrics
def run_metrics(d, tag, state) -> dict:
    """Every pre-registered run metric that the run's state allows."""
    out = {"status": state}
    ev = evaluations(d) if (d / "evaluations.jsonl.gz").exists() else []
    rows = speciation_rows(d) if (d / "speciation.csv").exists() else []
    by_gen = {}
    for e in ev:
        by_gen.setdefault(e["generation"], []).append(e)
    gens = sorted(by_gen)
    out["generations"] = len(gens)
    out["max_species"] = max((int(r["species"]) for r in rows), default=None)
    if tag == "static":
        out["crashed"] = state == "static_crash"
        out["crash_generation"] = gens[-1] if state == "static_crash" and gens else None
    if state != "ok":
        return out
    prev, top, gain, carried = set(), [], [], []
    for g in gens:
        ids = {e["genome_id"] for e in by_gen[g]}
        if g in WINDOW:
            new = sorted((e["fit_acc_pre"] for e in by_gen[g] if e["genome_id"] not in prev), reverse=True)
            top.append(statistics.mean(new[:TOP]))
            ref = [e for e in by_gen[g] if e["refined"]]
            gain.append(statistics.mean(e["fit_acc_post"] - e["fit_acc_pre"] for e in ref))
            carried.append(sum(e["genome_id"] in prev for e in ref) / len(ref))
        prev = ids
    win = [r for r in rows if int(r["generation"]) in WINDOW]
    sel = json.loads((d / "selection.json").read_text())["champion"]
    out.update(M1=statistics.mean(top),
               M3_cw=statistics.mean(float(r["conn_weight_mean"]) for r in win),
               M3_dist=statistics.mean(float(r["dist_mean"]) for r in win),
               M4_T=statistics.mean(float(r["threshold"]) for r in win),
               M5=sel["val_acc"], champion_conns=sel["conns"],
               refine_gain=statistics.mean(gain), refined_slots_carried=statistics.mean(carried))
    comps = [c for c in rows[0] if c.endswith("_mean") and c not in ("dist_mean", "mean_abs_w")]
    out["dist_additive_err"] = max(abs(float(r["dist_mean"]) - sum(float(r[c]) for c in comps)) for r in rows)
    refined = [e for e in ev if e["refined"]]
    if refined and "shuffle" in refined[0]:
        out["moved_fraction"] = (sum(e["shuffle"]["positions_moved"] for e in refined)
                                 / max(1, sum(len(e["theta_used_values"]) for e in refined)))
        out["acc_drop"] = statistics.mean(e["fit_acc_post"] - e["fit_acc_inherited"] for e in refined)
    return out


def collect(status) -> dict:
    return {k: run_metrics(RUNS / run_id(*k), k[0], v) for k, v in status.items()}


# ------------------------------------------------------------------ statistics
def pair_diffs(metrics, metric, a, b, tag, fill=None):
    """dataset -> paired differences A - B over complete pairs (fill: value
    for a run whose metric is missing, used only by the sensitivity analysis)."""
    out = {}
    for ds in DATASETS:
        d = []
        for seed in SEEDS:
            va = metrics[(tag, a, ds, seed)].get(metric)
            vb = metrics[(tag, b, ds, seed)].get(metric)
            if fill is not None:
                va = fill[ds] if va is None else va
                vb = fill[ds] if vb is None else vb
            if va is not None and vb is not None:
                d.append(va - vb)
        out[ds] = np.array(d, dtype=float)
    return out


def contrast(name, diffs):
    """delta, 95% bootstrap CI, one-sided sign-flip p, per-dataset results."""
    present = [ds for ds in DATASETS if len(diffs[ds])]
    if not present:
        return {"name": name, "delta": None, "ci": None, "p_one_sided": 1.0, "per_dataset": {},
                "n": {ds: 0 for ds in DATASETS}}
    rng = np.random.default_rng(np.random.SeedSequence([BASE_SEED, zlib.crc32(name.encode())]))
    delta = float(np.mean([diffs[ds].mean() for ds in present]))
    boots, flips, per = [], [], {}
    for ds in present:
        d = diffs[ds]
        bm = d[rng.integers(0, len(d), size=(BOOT, len(d)))].mean(axis=1)
        boots.append(bm)
        per[ds] = {"delta": float(d.mean()), "n": len(d), "positive": int(np.sum(d > 0)),
                   "negative": int(np.sum(d < 0)),
                   "ci": [float(np.quantile(bm, 0.025)), float(np.quantile(bm, 0.975))]}
    for ds in present:
        d = diffs[ds]
        flips.append((d * rng.choice([-1.0, 1.0], size=(FLIPS, len(d)))).mean(axis=1))
    boot = np.mean(boots, axis=0)
    null = np.mean(flips, axis=0)
    p = float((1 + np.sum(null >= delta - 1e-12)) / (1 + FLIPS))
    return {"name": name, "delta": delta, "ci": [float(np.quantile(boot, 0.025)),
                                                  float(np.quantile(boot, 0.975))],
            "p_one_sided": p, "per_dataset": per, "n": {ds: len(diffs[ds]) for ds in DATASETS}}


def holm(results):
    order = sorted(range(len(results)), key=lambda i: results[i]["p_one_sided"])
    running = 0.0
    for rank, i in enumerate(order):
        running = max(running, min(1.0, (len(results) - rank) * results[i]["p_one_sided"]))
        results[i]["p_holm"] = running
    return results


def decide(r, delta_min):
    if r["delta"] is None:
        return "not testable"
    if r["p_holm"] < ALPHA and r["delta"] >= delta_min:
        return "supported"
    if r["ci"][1] < delta_min:
        return "falsified"
    return "inconclusive"


def heterogeneous(r):
    return any((v["ci"][0] > 0 and r["delta"] < 0) or (v["ci"][1] < 0 and r["delta"] > 0)
               for v in r.get("per_dataset", {}).values())


def mcnemar(metrics, a, b):
    """Exact one-sided McNemar: static arm A crashes more often than B."""
    pa = [(metrics[("static", a, ds, s)].get("crashed"), metrics[("static", b, ds, s)].get("crashed"))
          for ds in DATASETS for s in SEEDS]
    nb = sum(1 for x, y in pa if x and not y)
    nc = sum(1 for x, y in pa if y and not x)
    n = nb + nc
    if n == 0:
        return {"a_only": 0, "b_only": 0, "p_one_sided": 1.0, "p_opposite": 1.0, "testable": False}
    tail = lambda k: sum(comb(n, i) for i in range(k, n + 1)) / 2 ** n   # noqa: E731
    return {"a_only": nb, "b_only": nc, "p_one_sided": tail(nb), "p_opposite": tail(nc), "testable": True}


# ------------------------------------------------------------------ report
def fmt(r):
    if r.get("delta") is None:
        return "no complete pairs"
    return (f"delta {r['delta']:+.4f}  95% CI [{r['ci'][0]:+.4f}, {r['ci'][1]:+.4f}]  "
            + (f"p {r['p_one_sided']:.4f}  " if "p_one_sided" in r else "")
            + (f"Holm p {r['p_holm']:.4f}  " if "p_holm" in r else "")
            + "per dataset " + ", ".join(f"{ds} {v['delta']:+.3f} ({v['positive']}+/{v['negative']}-, n {v['n']})"
                                         for ds, v in r["per_dataset"].items()))


def ms(v):
    v = [x for x in v if x is not None]
    if not v:
        return "-"
    return f"{statistics.mean(v):.3f} ± {statistics.stdev(v):.3f}" if len(v) > 1 else f"{v[0]:.3f}"


def analyse(metrics, status) -> dict:
    out = {"window": [WINDOW.start, WINDOW.stop - 1], "seeds": list(SEEDS)}
    bad_add = [run_id(*k) for k, m in metrics.items() if m.get("dist_additive_err", 0) > 1e-9]
    if bad_add:
        raise SystemExit(f"dist_mean != sum of component means in {bad_add[:3]}")

    fam1 = holm([{**contrast(h, pair_diffs(metrics, m, a, b, "adapt")), "metric": m, "a": a, "b": b,
                  "threshold": t} for h, m, a, b, t in FAMILY1])
    fam2 = [{**contrast(h, pair_diffs(metrics, m, a, b, "adapt")), "metric": m, "a": a, "b": b,
             "threshold": t} for h, m, a, b, t in FAMILY2]
    crash = [{"name": n, "a": a, "b": b, **mcnemar(metrics, a, b)} for n, a, b in CRASH_TESTS]
    fam2_all = holm(fam2 + crash)
    for r in fam1 + fam2:
        r["decision"] = decide(r, r["threshold"])
        r["heterogeneous"] = r["delta"] is not None and heterogeneous(r)
    for r in crash:
        r["decision"] = ("not testable: no discordant pairs" if not r["testable"] else
                         "supported" if r["p_holm"] < ALPHA else
                         "falsified (opposite direction)" if r["p_opposite"] < ALPHA else "inconclusive")
    out["family1"], out["family2"] = fam1, fam2_all
    out["two_sided"] = [{**contrast(n, pair_diffs(metrics, m, a, b, t)), "metric": m, "a": a, "b": b,
                         "regime": t} for n, m, a, b, t in TWO_SIDED]
    out["static_survivor_conditioned"] = [
        {**contrast(f"static_{m}_{a}_{b}", pair_diffs(metrics, m, a, b, "static")), "metric": m, "a": a, "b": b}
        for m, a, b in STATIC_SECONDARY]

    adaptive_fail = [k for k, v in status.items() if k[0] == "adapt" and v != "ok"]
    if adaptive_fail:
        fill = {ds: min(m["M5"] for k, m in metrics.items() if k[2] == ds and m.get("M5") is not None)
                for ds in DATASETS}
        out["sensitivity_failed_adaptive_as_worst"] = [
            {**contrast(f"sens_{h}", pair_diffs(metrics, m, a, b, "adapt", fill)), "metric": m}
            for h, m, a, b, _ in FAMILY1 if m == "M5"]
    out["adaptive_failures"] = [run_id(*k) for k in adaptive_fail]

    s_runs = [m for k, m in metrics.items() if k[0] == "adapt" and k[1] == "shuffled" and "moved_fraction" in m]
    moved = statistics.mean(m["moved_fraction"] for m in s_runs) if s_runs else None
    drop = {ds: statistics.mean(m["acc_drop"] for k, m in metrics.items()
                                if k[:3] == ("adapt", "shuffled", ds) and "acc_drop" in m)
            for ds in DATASETS if any(k[:3] == ("adapt", "shuffled", ds) and "acc_drop" in m
                                      for k, m in metrics.items())}
    out["manipulation"] = {"moved_fraction": moved, "weak": moved is not None and moved < 0.5,
                           "acc_drop": drop, "functionally_weak": [ds for ds, v in drop.items() if v < 0.02]}

    h = {r["name"]: r["decision"] for r in fam1}
    st = next(r for r in out["static_survivor_conditioned"] if r["metric"] == "M5" and r["b"] == "shuffled")
    static_ok = st["delta"] is not None and min(st["n"].values()) >= 5
    if h["H4"] == "falsified":
        verdict = "A1 Lamarckian advantage not replicated on fresh seeds; mechanism results descriptive"
    elif h["H2"] == "supported" and h["H3"] == "supported":
        verdict = ("alignment supported in both regimes" if static_ok and st["delta"] > 0 else
                   "alignment supported in the adaptive regime only; threshold-response alternative "
                   "not excluded")
    elif h["H3"] == "falsified" and h["H4"] == "supported":
        verdict = ("alignment hypothesis rejected: the Lamarckian benefit does not depend on writing "
                   "refined values back to the genes they were refined for")
    else:
        verdict = "inconclusive"
    out["verdict"] = verdict
    return out


def print_report(metrics, status, res):
    print("per arm (mean ± sd over seeds 200-209; generations 15-29 unless noted)\n")
    for tag in REGIMES:
        for ds in DATASETS:
            for strat in STRATS:
                ms_ = [metrics[(tag, strat, ds, s)] for s in SEEDS]
                ok = [m for m in ms_ if m["status"] == "ok"]
                crashed = sum(m["status"] == "static_crash" for m in ms_)
                label = " (survivor-conditioned)" if tag == "static" and crashed else ""
                print(f"  {tag:6} {ds:7} {strat:8} complete {len(ok):2}/10 crashed {crashed:2} | "
                      f"M1 {ms([m.get('M1') for m in ok])} | cw {ms([m.get('M3_cw') for m in ok])} | "
                      f"dist {ms([m.get('M3_dist') for m in ok])} | T {ms([m.get('M4_T') for m in ok])} | "
                      f"val {ms([m.get('M5') for m in ok])}{label}")
    print("\nfamily 1 (confirmatory, adaptive, Holm over H1-H4)")
    for r in res["family1"]:
        print(f"  {r['name']} {r['metric']} {r['a']} - {r['b']} (threshold {r['threshold']}): "
              f"{r['decision']}{' [heterogeneous]' if r['heterogeneous'] else ''}\n      {fmt(r)}")
    print("\nfamily 2 (mechanism / confounds, Holm over P3a, P4a, P4b)")
    for r in res["family2"]:
        if "a_only" in r:
            print(f"  {r['name']} static crashes {r['a']} vs {r['b']}: {r['decision']} — "
                  f"{r['a_only']} pairs only {r['a']}, {r['b_only']} only {r['b']}, "
                  f"p {r['p_one_sided']:.4f}, Holm p {r['p_holm']:.4f}")
        else:
            print(f"  {r['name']} {r['metric']} {r['a']} - {r['b']} (threshold {r['threshold']}): "
                  f"{r['decision']}\n      {fmt(r)}")
    print("\ntwo-sided estimates (no test)")
    for r in res["two_sided"]:
        print(f"  {r['name']} {r['metric']} {r['a']} - {r['b']} ({r['regime']}): {fmt(r)}")
    print("\nstatic regime, complete pairs only — SURVIVOR-CONDITIONED, secondary")
    for r in res["static_survivor_conditioned"]:
        print(f"  {r['metric']} {r['a']} - {r['b']}: {fmt(r)}")
    if "sensitivity_failed_adaptive_as_worst" in res:
        print(f"\nadaptive failures {res['adaptive_failures']}; sensitivity (failed run = dataset minimum):")
        for r in res["sensitivity_failed_adaptive_as_worst"]:
            print(f"  {r['name']}: {fmt(r)}")
    man = res["manipulation"]
    print(f"\nmanipulation: {man['moved_fraction']:.1%} of refined parameters moved"
          f"{' (WEAK)' if man['weak'] else ''}; fit-accuracy drop of the written theta "
          + ", ".join(f"{ds} {v:+.3f}" for ds, v in man["acc_drop"].items())
          + (f"; functionally weak on {man['functionally_weak']}" if man["functionally_weak"] else ""))
    print(f"\nverdict (pre-registered rule): {res['verdict']}")


def main(argv) -> int:
    if "--check-commands" in argv:
        return check_commands()
    code, status = check_results(quiet="--check-results" not in argv)
    if "--check-results" in argv or code:
        if code and "--check-results" not in argv:
            check_results()
            print("results incomplete or unexpected failures — no analysis")
        return code
    metrics = collect(status)
    res = analyse(metrics, status)
    print_report(metrics, status, res)
    out = RUNS / "a2_analysis.json"
    blob = json.dumps({"results": res, "status": {run_id(*k): v for k, v in status.items()},
                       "metrics": {run_id(*k): m for k, m in metrics.items()}}, indent=1, sort_keys=True)
    if out.exists() and out.read_text() != blob:
        print(f"{out} exists with different content — not overwritten", file=sys.stderr)
        return 1
    out.write_text(blob)
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
