"""Gate A1 allocation study: validation tables and the pre-registered rule.

    python analyze_a1.py

Reads each run's selection.json (champion VALIDATION accuracy and size) and
budget.json; never held-out. Exits non-zero, without choosing, if any of the
135 runs is missing or failed.

Rule (fixed before the runs): the settled allocation is the one with the
highest mean champion validation accuracy over its 30 cells (2 strategies x
3 datasets x 5 seeds). An exact tie goes to the allocation with more
generations, then to fewer steps per genome. It is used for both
strategies in the frontier, the <= 6-connection track and the mechanism
experiment. Spread is the sample standard deviation over the 5 seeds.
"""

from __future__ import annotations

import json
import os
import statistics
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
RUNS = Path(os.environ.get("Q2_RUNS", HERE / "runs"))   # override for testing only
ALLOCS = {"a10x100": (10, 1.0, 30), "a50x100": (50, 1.0, 6),
          "a50x20": (50, 0.2, 30), "a200x05": (200, 0.05, 30)}
STRATS = ("lamarck", "baldwin")
DATASETS = ("xor", "spiral", "spiral3")
SEEDS = range(5)


def champion(run_id):
    d = RUNS / run_id
    if (d / "failure.json").exists() or not (d / "selection.json").exists():
        return None
    c = json.loads((d / "selection.json").read_text())["champion"]
    return c["val_acc"], c["conns"]


def ms(values):
    return f"{statistics.mean(values):.3f} ± {statistics.stdev(values):.3f}"


def main() -> int:
    missing = []
    cells = {}
    for ds in DATASETS:
        for seed in SEEDS:
            rid = f"a1_plain_g30_{ds}_s{seed}"
            cells[("plain", "none", ds, seed)] = champion(rid) or missing.append(rid)
            for tag in ALLOCS:
                for strat in STRATS:
                    rid = f"a1_{tag}_{strat}_{ds}_s{seed}"
                    cells[(tag, strat, ds, seed)] = champion(rid) or missing.append(rid)
    ok = {k: v for k, v in cells.items() if v}

    print("champion validation accuracy, mean ± sd over seeds 0-4 (connections in brackets)\n")
    print(f"{'allocation (steps/frac/gens)':30} {'strategy':8} " + " ".join(f"{d:>22}" for d in DATASETS))
    for tag, (steps, frac, gens) in [("plain", (0, 0, 30))] + list(ALLOCS.items()):
        for strat in (("none",) if tag == "plain" else STRATS):
            parts = []
            for ds in DATASETS:
                v = [ok[(tag, strat, ds, s)] for s in SEEDS if (tag, strat, ds, s) in ok]
                parts.append(f"{ms([x[0] for x in v])} ({statistics.mean(x[1] for x in v):.1f})"
                             if len(v) >= 2 else "   -")
            label = "plain NEAT, 0 steps, 30 gens" if tag == "plain" else f"{tag} ({steps}/{frac:g}/{gens})"
            print(f"{label:30} {strat:8} " + " ".join(f"{p:>22}" for p in parts))

    if missing:
        print(f"\n{len(missing)} runs missing or failed — no allocation chosen:")
        for m in missing:
            print("  ", m)
        return 1

    pooled = {tag: statistics.mean(ok[(tag, s, d, k)][0] for s in STRATS for d in DATASETS for k in SEEDS)
              for tag in ALLOCS}
    print("\npooled mean over 30 cells: " + ", ".join(f"{t} {v:.4f}" for t, v in pooled.items()))
    chosen = max(ALLOCS, key=lambda t: (pooled[t], ALLOCS[t][2], -ALLOCS[t][0]))
    print(f"rule: max pooled validation mean; ties -> more generations, then fewer steps  =>  {chosen} "
          f"({ALLOCS[chosen][0]} steps x {ALLOCS[chosen][1]:.0%} x {ALLOCS[chosen][2]} generations)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
