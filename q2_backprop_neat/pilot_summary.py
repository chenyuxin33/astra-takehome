"""Summarise the exploratory pilots and apply the pre-registered rules.

    python pilot_summary.py lr     # pilot 1b -> the learning rate
    python pilot_summary.py lam    # pilot 2b -> the formal lambda grid
    python pilot_summary.py lr --static   # the static-threshold pilot 1 (diagnostic)

The primary pilots are the adaptive-speciation runs pilot1b_* / pilot2b_*.
--static summarises the preserved static-threshold runs pilot1_* / pilot2_*
(preliminary mechanism evidence, not used for any choice).

Reads only each run's selection.json / failure.json: champion VALIDATION
accuracy and connection count. Held-out is never read. Exits non-zero if
any expected run is missing or failed, after printing what it found.

Rules (fixed before the pilots run):

lr   Choose the lr with the highest mean champion validation accuracy over
     all 24 cells (2 allocations x 2 strategies x 3 datasets x 2 seeds);
     an exact tie goes to the smaller lr. One lr is used for every formal run.

lam  C(l) = mean champion connections, A(l) = mean champion validation
     accuracy, each over the 12 cells (2 strategies x 3 datasets x 2 seeds).
     lam_lo = the largest pilot l > 0 with C(l) >= 0.85 C(0)  (barely bites),
              or 0.001 / 4 if there is none;
     lam_hi = the smallest pilot l with C(l) <= 3 or A(l) <= A(0) - 0.15
              (penalty dominates), or 0.064 * 4 if there is none.
     If lam_hi <= lam_lo, lam_hi = 16 * lam_lo.
     Formal grid = {0} plus 5 geometric steps from lam_lo to lam_hi inclusive,
     rounded to 2 significant figures.
"""

from __future__ import annotations

import json
import os
import statistics
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
RUNS = Path(os.environ.get("Q2_RUNS", HERE / "runs"))   # override for testing only

LRS = ("0.01", "0.03", "0.1", "0.3")
ALLOCS = ("a10x100", "a200x05")
LAMS = ("0", "0.001", "0.004", "0.016", "0.064")
STRATS = ("lamarck", "baldwin")
DATASETS = ("xor", "spiral", "spiral3")
SEEDS = (100, 101)


def outcome(run_id):
    d = RUNS / run_id
    if (d / "failure.json").exists():
        return "failed", json.loads((d / "failure.json").read_text())["reason"]
    if not (d / "selection.json").exists():
        return "missing", None
    c = json.loads((d / "selection.json").read_text())["champion"]
    return "ok", (c["val_acc"], c["conns"])


def collect(ids):
    good, bad = {}, []
    for key, run_id in ids.items():
        status, value = outcome(run_id)
        if status == "ok":
            good[key] = value
        else:
            bad.append((run_id, status, value))
    return good, bad


def sig2(x: float) -> float:
    return float(f"{x:.2g}")


PREFIX = "b"


def lr_pilot() -> int:
    ids = {(lr, a, s, d, seed): f"pilot1{PREFIX}_lr{lr}_{a}_{s}_{d}_s{seed}"
           for lr in LRS for a in ALLOCS for s in STRATS for d in DATASETS for seed in SEEDS}
    good, bad = collect(ids)
    print(f"{'lr':>6} | " + " | ".join(f"{a} {s[:4]} val" for a in ALLOCS for s in STRATS)
          + " | all-cell mean val | mean conns | ok runs")
    means = {}
    for lr in LRS:
        cells = [good[k] for k in good if k[0] == lr]
        parts = []
        for a in ALLOCS:
            for s in STRATS:
                v = [good[k][0] for k in good if k[:3] == (lr, a, s)]
                parts.append(f"{statistics.mean(v):.3f}" if v else "  -  ")
        if cells:
            means[lr] = statistics.mean(c[0] for c in cells)
            print(f"{lr:>6} | " + " | ".join(f"{p:>16}" for p in parts)
                  + f" | {means[lr]:.4f} | {statistics.mean(c[1] for c in cells):.1f} | {len(cells)}/24")
    for d in DATASETS:
        print(f"  {d:8} per lr: " + ", ".join(
            f"{lr} {statistics.mean(good[k][0] for k in good if k[0] == lr and k[3] == d):.3f}"
            for lr in LRS if any(k[0] == lr and k[3] == d for k in good)))
    if bad:
        print(f"\n{len(bad)} runs not usable:")
        for b in bad:
            print("  ", *b)
        return 1
    chosen = max(LRS, key=lambda lr: (means[lr], -float(lr)))
    print(f"\nrule: max all-cell mean validation accuracy, ties -> smaller lr  =>  lr = {chosen}")
    return 0


def lam_pilot() -> int:
    ids = {(lam, s, d, seed): f"pilot2{PREFIX}_lam{lam}_a50x20_{s}_{d}_s{seed}"
           for lam in LAMS for s in STRATS for d in DATASETS for seed in SEEDS}
    good, bad = collect(ids)
    A, C = {}, {}
    print(f"{'lam':>6} | mean val acc | mean conns | per dataset val (conns) | ok runs")
    for lam in LAMS:
        cells = [good[k] for k in good if k[0] == lam]
        if not cells:
            continue
        A[lam] = statistics.mean(c[0] for c in cells)
        C[lam] = statistics.mean(c[1] for c in cells)
        per = ", ".join(
            f"{d} {statistics.mean(good[k][0] for k in good if k[0] == lam and k[2] == d):.3f} "
            f"({statistics.mean(good[k][1] for k in good if k[0] == lam and k[2] == d):.1f})"
            for d in DATASETS)
        print(f"{lam:>6} | {A[lam]:.4f} | {C[lam]:.1f} | {per} | {len(cells)}/12")
    if bad:
        print(f"\n{len(bad)} runs not usable:")
        for b in bad:
            print("  ", *b)
        return 1
    pos = [lam for lam in LAMS if float(lam) > 0]
    lo = [l for l in pos if C[l] >= 0.85 * C["0"]]
    hi = [l for l in pos if C[l] <= 3 or A[l] <= A["0"] - 0.15]
    lam_lo = float(lo[-1]) if lo else 0.001 / 4
    lam_hi = float(hi[0]) if hi else 0.064 * 4
    if lam_hi <= lam_lo:
        lam_hi = 16 * lam_lo
    grid = [0.0] + [sig2(lam_lo * (lam_hi / lam_lo) ** (i / 4)) for i in range(5)]
    print(f"\nlam_lo = {lam_lo:g}, lam_hi = {lam_hi:g}  =>  formal grid {grid}")
    return 0


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else ""
    if "--static" in sys.argv[2:]:
        PREFIX = ""
    if mode not in ("lr", "lam"):
        print(__doc__)
        raise SystemExit(2)
    raise SystemExit(lr_pilot() if mode == "lr" else lam_pilot())
