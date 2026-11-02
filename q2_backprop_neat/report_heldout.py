"""Gate C: the frozen held-out tables (run after evaluate_heldout.py).

    python report_heldout.py      # prints T1-T5, writes heldout_report.json

Reads heldout_manifest.json, heldout_results.json (whose manifest_sha256
must match) and the frozen A2 mechanism analysis runs/a2_analysis.json.
Applies exactly the rules frozen in the manifest; chooses nothing.
Mean ± sd is the sample sd over seeds; a single network's held-out
accuracy carries a Wilson 95% interval over the held-out points.
"""

from __future__ import annotations

import json
import math
import statistics
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from gatec_manifest import ALLOCS, DATASETS, LAMS, MANIFEST, RESULTS, STRATS, sha  # noqa: E402

A2_ANALYSIS = HERE / "runs" / "a2_analysis.json"
REPORT = HERE / "heldout_report.json"


def wilson(correct, n, z=1.959963984540054):
    p = correct / n
    centre = (p + z * z / (2 * n)) / (1 + z * z / n)
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return [centre - half, centre + half]


def arm(acc, ids):
    v = [acc[i] for i in ids]
    return {"mean": statistics.mean(v), "sd": statistics.stdev(v) if len(v) > 1 else None, "n": len(v),
            "runs": ids}


def single(acc, res, man, run_id):
    r, h = man["runs"][run_id], res["runs"][run_id]
    return {"run": run_id, "fit_acc": r["fit_acc"], "val_acc": r["val_acc"], "heldout_acc": h["heldout_acc"],
            "wilson95": wilson(h["correct"], h["n"]), "nodes": r["nodes"], "conns": r["conns"],
            "budget": r["budget"]}


def tables(man, res, a2):
    import analyze_a2 as Z
    acc = {k: v["heldout_acc"] for k, v in res["runs"].items()}
    sel = man["selections"]
    seeds = range(5)
    out = {"T1": {}, "T2": {}, "T4": {}, "T5": {}}
    for ds in DATASETS:
        out["T1"][ds] = {"single": single(acc, res, man, sel[ds]["unconstrained_best_single"]),
                         **{f"a200x05_{s}": arm(acc, [f"a1_a200x05_{s}_{ds}_s{k}" for k in seeds])
                            for s in STRATS}}
        t2 = {"plain_g30": arm(acc, [f"a1_plain_g30_{ds}_s{k}" for k in seeds])}
        for a in ALLOCS:
            for s in STRATS:
                t2[f"{a}_{s}"] = arm(acc, [f"a1_{a}_{s}_{ds}_s{k}" for k in seeds])
        for v in t2.values():
            v["val_mean"] = statistics.mean(man["runs"][i]["val_acc"] for i in v["runs"])
        out["T2"][ds] = t2
        t4 = {}
        for s in STRATS:
            for lam in LAMS:
                ids = [f"a1_a200x05_{s}_{ds}_s{k}" if lam == "0" else f"a3_lam{lam}_a200x05_{s}_{ds}_s{k}"
                       for k in seeds]
                t4[f"{s}_lam{lam}"] = {**arm(acc, ids),
                                       "conns_mean": statistics.mean(man["runs"][i]["conns"] for i in ids)}
        out["T4"][ds] = t4
        s_cap = sel[ds]["capped_arm"]
        capped = arm(acc, [f"a3_cap6_a200x05_{s_cap}_{ds}_s{k}" for k in seeds])
        unc_arm = arm(acc, [f"a1_a200x05_{s_cap}_{ds}_s{k}" for k in seeds])
        le6 = single(acc, res, man, sel[ds]["best_single_le6"])
        unc = out["T1"][ds]["single"]
        out["T5"][ds] = {"capped_arm": {"strategy": s_cap, **capped}, "unconstrained_arm": unc_arm,
                         "arm_difference": capped["mean"] - unc_arm["mean"], "best_single_le6": le6,
                         "unconstrained_single": unc["run"],
                         "single_difference": le6["heldout_acc"] - unc["heldout_acc"]}

    status = {(s, ds, k): "ok" for s in Z.STRATS for ds in Z.DATASETS for k in Z.SEEDS}
    held = {(s, ds, k): acc[Z.run_id(s, ds, k)] for s, ds, k in status}
    final, as_ab = Z.final_family(held, status)
    mech = {r["name"]: r["decision"] for r in a2["results"]["mechanism"]}
    flags_m1 = (a2["results"]["destructive_caveat_M1"], a2["results"]["materially_worse_M1"])
    flags_final = Z.destructive(as_ab)
    dec = mech | {r["name"]: r["decision"] for r in final}
    verdict, notes = Z.verdict(dec, flags_m1, flags_final)
    out["T3"] = {"mechanism_frozen": mech, "final": final, "as_minus_ab_heldout": as_ab,
                 "destructive_heldout": list(flags_final), "verdict": verdict, "notes": notes}
    return out


def ms(a):
    return f"{a['mean']:.3f} ± {a['sd']:.3f} (n {a['n']})"


def print_tables(t):
    print("T1 headline (single network = best-validation A1 a200x05 champion)")
    for ds, v in t["T1"].items():
        s = v["single"]
        print(f"  {ds:7} {s['run']}: fit {s['fit_acc']:.3f} val {s['val_acc']:.3f} held-out {s['heldout_acc']:.3f} "
              f"[{s['wilson95'][0]:.3f}, {s['wilson95'][1]:.3f}] | {s['nodes']} nodes {s['conns']} conns | "
              f"{s['budget']} | arms: baldwin {ms(v['a200x05_baldwin'])}, lamarck {ms(v['a200x05_lamarck'])}")
    print("\nT2 allocation study (held-out mean ± sd over seeds 0-4; validation mean)")
    for ds, rows in t["T2"].items():
        for k, v in rows.items():
            print(f"  {ds:7} {k:18} {ms(v)}   val {v['val_mean']:.3f}")
    print("\nT3 A2 final-performance family (Holm over H3, H4; H0: delta <= 0.02)")
    for r in t["T3"]["final"]:
        print(f"  {r['name']} {r['a']} - {r['b']}: {r['decision']}  delta {r['delta']:+.4f} CI "
              f"[{r['ci'][0]:+.4f}, {r['ci'][1]:+.4f}] p {r['p_one_sided']:.4f} Holm {r['p_holm']:.4f}")
    a = t["T3"]["as_minus_ab_heldout"]
    print(f"  AS - AB held-out: delta {a['delta']:+.4f} CI [{a['ci'][0]:+.4f}, {a['ci'][1]:+.4f}]")
    print(f"  mechanism (frozen): {t['T3']['mechanism_frozen']}\n  verdict: {t['T3']['verdict']}")
    for n in t["T3"]["notes"]:
        print(f"    note: {n}")
    print("\nT4 complexity frontier (held-out mean ± sd; mean champion connections)")
    for ds, rows in t["T4"].items():
        for k, v in rows.items():
            print(f"  {ds:7} {k:18} {ms(v)}   conns {v['conns_mean']:.1f}")
    print("\nT5 <= 6 connections vs unconstrained")
    for ds, v in t["T5"].items():
        b = v["best_single_le6"]
        print(f"  {ds:7} capped arm {v['capped_arm']['strategy']} {ms(v['capped_arm'])} vs lam 0 "
              f"{ms(v['unconstrained_arm'])} (diff {v['arm_difference']:+.3f}); best single <= 6 {b['run']} "
              f"{b['heldout_acc']:.3f} [{b['wilson95'][0]:.3f}, {b['wilson95'][1]:.3f}] {b['conns']} conns vs "
              f"{v['unconstrained_single']} (diff {v['single_difference']:+.3f})")


def main(argv, *, manifest_path=MANIFEST, results=RESULTS, a2_path=A2_ANALYSIS, out=REPORT) -> int:
    if not results.exists():
        print(f"no {results} — Gate C evaluation has not run", file=sys.stderr)
        return 2
    man = json.loads(manifest_path.read_text())
    res = json.loads(results.read_text())
    if res.get("manifest_sha256") != sha(manifest_path) or set(res["runs"]) != set(man["runs"]):
        print("results do not belong to this manifest", file=sys.stderr)
        return 1
    t = tables(man, res, json.loads(a2_path.read_text()))
    print_tables(t)
    blob = json.dumps(t, indent=1, sort_keys=True) + "\n"
    if out.exists() and out.read_text() != blob:
        print(f"{out} exists with different content — not overwritten", file=sys.stderr)
        return 1
    out.write_text(blob)
    print(f"\nwrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
