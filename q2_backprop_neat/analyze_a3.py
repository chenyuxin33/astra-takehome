"""Gate A3: complexity frontier and the <= 6-connection track (validation only).

    python analyze_a3.py --check-commands   # before running: A3 vs A1 identity
    python analyze_a3.py                    # after running: tables + <= 6 selections

Reads each run's args.json / run_meta.json / selection.json. Never reads
held-out data. Exits non-zero if a check fails or any run is missing.

Frontier: lambda in {0, 0.001, 0.0028, 0.008, 0.023, 0.064} at a200x05,
lr 0.1, adaptive speciation, seeds 0-4, both strategies, 3 datasets. The
lambda = 0 point is the existing A1 runs a1_a200x05_<strategy>_<dataset>_s<seed>;
the 150 positive-lambda runs are a3_lam<lambda>_a200x05_<strategy>_<dataset>_s<seed>.

<= 6 track: a3_cap6_a200x05_<strategy>_<dataset>_s<seed>: --max-conns 6,
lambda 0, a200x05, lr 0.1, adaptive speciation, seeds 0-4.

Selection rules (validation only, fixed before the runs):
  capped arm per dataset   the strategy with the higher mean champion
                           validation accuracy over its 5 seeds; ties ->
                           fewer mean connections, then "baldwin" before
                           "lamarck". Reported as mean ± sd over the 5 seeds.
  best single <= 6 network per dataset: among every capped champion and
                           every frontier champion (all lambda, both
                           strategies) with <= 6 enabled connections, the
                           highest validation accuracy; ties -> fewer
                           connections, then smaller lambda (capped = 0),
                           capped before frontier, strategy name, seed.
  unconstrained comparators per dataset: the lambda = 0 frontier arm with
                           the strategy chosen by the capped-arm rule above
                           (mean ± sd), and the best single lambda = 0
                           champion by the same ordering without the cap.
"""

from __future__ import annotations

import json
import os
import shlex
import statistics
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
RUNS = Path(os.environ.get("Q2_RUNS", HERE / "runs"))   # override for testing only

LAMS = ("0", "0.001", "0.0028", "0.008", "0.023", "0.064")
STRATS = ("baldwin", "lamarck")
DATASETS = ("xor", "spiral", "spiral3")
SEEDS = range(5)
CORE = ["main.py", "refine.py", "splits.py", "speciation.py", "capped_genome.py",
        "champion_io.py", "network.py", "budget.py", "datasets.py", "neat_config.ini"]
DERIVED = {"pop_size", "quota", "generations_planned", "steps_planned"}


def frontier_id(lam, strat, ds, seed):
    return (f"a1_a200x05_{strat}_{ds}_s{seed}" if lam == "0"
            else f"a3_lam{lam}_a200x05_{strat}_{ds}_s{seed}")


def cap_id(strat, ds, seed):
    return f"a3_cap6_a200x05_{strat}_{ds}_s{seed}"


def core_same(c1, c2) -> bool:
    return subprocess.run(["git", "diff", "--quiet", c1, c2, "--", *CORE], cwd=HERE).returncode == 0


def check_commands() -> int:
    """Each frontier command parses to the matched A1 run's arguments except
    --lam and --run-id; capped commands differ only in --max-conns and --run-id."""
    import main as M
    dry = subprocess.run(["bash", "formal.sh", "a3"], cwd=HERE, capture_output=True, text=True,
                         env={**os.environ, "DRY": "1"}).stdout.splitlines()
    cmds = [l.split("main.py ", 1)[1] for l in dry if "main.py " in l]
    bad, n_front, n_cap = [], 0, 0
    commits = set()
    for cmd in cmds:
        new = vars(M.parse_args(shlex.split(cmd)))
        ref_id = f"a1_a200x05_{new['inherit']}_{new['dataset']}_s{new['seed']}"
        ref = json.loads((RUNS / ref_id / "args.json").read_text())
        commits.add(json.loads((RUNS / ref_id / "run_meta.json").read_text())["git_commit"])
        allowed = {"run_id", "lam"} if new["max_conns"] is None else {"run_id", "max_conns"}
        n_front += new["max_conns"] is None
        n_cap += new["max_conns"] is not None
        diff = {k for k in new if k not in DERIVED and _norm(new[k]) != _norm(ref.get(k))} - allowed
        if diff:
            bad.append((new["run_id"], sorted(diff)))
        if new["max_conns"] is not None and new["lam"] != 0.0:
            bad.append((new["run_id"], ["capped lam != 0"]))
    head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=HERE, capture_output=True, text=True).stdout.strip()
    same = all(core_same(c, head) for c in commits)
    print(f"{len(cmds)} A3 commands: {n_front} frontier, {n_cap} capped")
    print(f"argument differences beyond --lam / --max-conns / --run-id: {bad or 'none'}")
    print(f"core execution files identical between the A1 run commit(s) {sorted(c[:10] for c in commits)} "
          f"and HEAD {head[:10]}: {same}")
    return 0 if len(cmds) == 180 and n_front == 150 and n_cap == 30 and not bad and same else 1


def _norm(v):
    return list(v) if isinstance(v, tuple) else v


def champion(run_id):
    d = RUNS / run_id
    if (d / "failure.json").exists() or not (d / "selection.json").exists():
        return None
    c = json.loads((d / "selection.json").read_text())["champion"]
    return {"val": c["val_acc"], "conns": c["conns"]}


def ms(v):
    return f"{statistics.mean(v):.3f} ± {statistics.stdev(v):.3f}" if len(v) > 1 else "-"


def strategy_rule(arm):
    """arm: strategy -> list of champions. Higher mean val, then fewer conns, then name."""
    return min(arm, key=lambda s: (-statistics.mean(c["val"] for c in arm[s]),
                                   statistics.mean(c["conns"] for c in arm[s]), s))


def main() -> int:
    if "--check-commands" in sys.argv:
        return check_commands()
    missing = []
    front, cap = {}, {}
    for ds in DATASETS:
        for strat in STRATS:
            for seed in SEEDS:
                for lam in LAMS:
                    rid = frontier_id(lam, strat, ds, seed)
                    front[(lam, strat, ds, seed)] = champion(rid) or missing.append(rid)
                rid = cap_id(strat, ds, seed)
                cap[(strat, ds, seed)] = champion(rid) or missing.append(rid)

    print("frontier: champion validation accuracy | enabled connections (mean ± sd over seeds 0-4)\n")
    for ds in DATASETS:
        print(ds)
        for strat in STRATS:
            for lam in LAMS:
                v = [front[(lam, strat, ds, k)] for k in SEEDS if front.get((lam, strat, ds, k))]
                print(f"  {strat:8} lam {lam:>6}: val {ms([c['val'] for c in v])} | "
                      f"conns {ms([c['conns'] for c in v])}  (n={len(v)})")
            v = [cap[(strat, ds, k)] for k in SEEDS if cap.get((strat, ds, k))]
            print(f"  {strat:8} cap <= 6  : val {ms([c['val'] for c in v])} | "
                  f"conns {ms([c['conns'] for c in v])}  (n={len(v)})")
    if missing:
        print(f"\n{len(missing)} runs missing or failed — no selection made:")
        for m in missing:
            print("  ", m)
        return 1

    print("\n<= 6 selections (validation only):")
    for ds in DATASETS:
        arm = {s: [cap[(s, ds, k)] for k in SEEDS] for s in STRATS}
        s_cap = strategy_rule(arm)
        pool = [(c["val"], -c["conns"], 0.0, 0, s, k, cap_id(s, ds, k), c)
                for s in STRATS for k in SEEDS for c in [cap[(s, ds, k)]]]
        pool += [(c["val"], -c["conns"], float(lam), 1, s, k, frontier_id(lam, s, ds, k), c)
                 for lam in LAMS for s in STRATS for k in SEEDS
                 for c in [front[(lam, s, ds, k)]] if c["conns"] <= 6]
        best = min(pool, key=lambda t: (-t[0], -t[1], t[2], t[3], t[4], t[5]))
        unc = {s: [front[("0", s, ds, k)] for k in SEEDS] for s in STRATS}
        unc_pool = [(c["val"], -c["conns"], s, k, frontier_id("0", s, ds, k))
                    for s in STRATS for k in SEEDS for c in [front[("0", s, ds, k)]]]
        unc_best = min(unc_pool, key=lambda t: (-t[0], -t[1], t[2], t[3]))
        print(f"  {ds:8} capped arm: {s_cap} (val {ms([c['val'] for c in arm[s_cap]])}); "
              f"best single <= 6: {best[6]} (val {best[0]:.3f}, {best[7]['conns']} conns)")
        print(f"  {'':8} unconstrained: lam 0 {s_cap} (val {ms([c['val'] for c in unc[s_cap]])}); "
              f"best single: {unc_best[4]} (val {unc_best[0]:.3f}, {-unc_best[1]} conns)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
