"""Audit Q2 runs against the run invariants.

    python audit_run.py a1_a10x100_lamarck_xor_s0 [more run ids ...]
    python audit_run.py --prefix pilot2b_          # every run dir with that prefix

Reads only the run's own artifacts, re-derives each quantity with its own
parsing, and exits non-zero if any check fails. Read-only; touches no
held-out data (it reads fit / validation only, through champion_io).
"""

from __future__ import annotations

import csv
import gzip
import json
import re
import subprocess
import sys
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from champion_io import ChampionMismatch, load_champion  # noqa: E402
from splits import split_info  # noqa: E402

BUDGET = 30_000
PROTECTED = ("q2_backprop_neat/", "q1_slimevolley/budget.py", "q3_v3/evo/budget.py")


def audit(run_dir: Path) -> list[tuple[str, bool, str]]:
    out: list[tuple[str, bool, str]] = []

    def check(name, ok, detail=""):
        out.append((name, bool(ok), detail))
        return bool(ok)

    def load(name):
        p = run_dir / name
        return json.loads(p.read_text()) if p.exists() else None

    args, meta, budget = load("args.json"), load("run_meta.json"), load("budget.json")
    if not check("args.json, run_meta.json, budget.json present", args and meta and budget):
        return out
    fail = load("failure.json")
    if not check("no failure.json", fail is None, (fail or {}).get("reason", "")[:120]):
        return out

    commit = meta.get("git_commit") or ""
    modified = [l for l in meta.get("git_dirty", []) if not l.startswith("??")
                and any(p in l for p in PROTECTED)]
    check("commit recorded; no tracked Q2 or budget file modified at run time",
          commit and not modified, f"{commit[:10]}, modified {modified}")
    if commit and Path(args["config"]).name == "neat_config.ini" and Path(args["config"]).parent == HERE:
        at_commit = subprocess.run(["git", "show", f"{commit}:q2_backprop_neat/neat_config.ini"],
                                   cwd=HERE, capture_output=True).stdout
        check("saved neat_config.ini == the config at the recorded commit",
              (run_dir / "neat_config.ini").read_bytes() == at_commit)

    try:
        _, _, sel = load_champion(run_dir)
        check("load_champion: hashes, theta, fit/val accuracies all verified", True,
              f"val {sel['champion']['val_acc']:.4f}, {sel['champion']['conns']} conns")
    except (ChampionMismatch, FileNotFoundError) as e:
        check("load_champion: hashes, theta, fit/val accuracies all verified", False, str(e))
        return out

    with gzip.open(run_dir / "evaluations.jsonl.gz", "rt", encoding="utf-8") as fh:
        ev = [json.loads(l) for l in fh]
    with (run_dir / "fitness_history.csv").open() as fh:
        hist = list(csv.DictReader(fh))
    logged = sum(e["steps"] for e in ev)
    check("spent <= 30,000 and spent == planned == per-generation == re-summed log",
          budget["spent"] <= BUDGET and budget["spent"] == args["steps_planned"]
          == sum(budget["per_generation"]) == logged == budget["eligible_steps"],
          f"{budget['spent']:,} spent, {logged:,} in the log")
    check("generations == planned, population never below the refinement quota",
          len(hist) == args["generations_planned"]
          and all(int(h["pop"]) >= args["quota"] for h in hist), f"{len(hist)} generations")

    by_gen = defaultdict(list)
    for e in ev:
        by_gen[e["generation"]].append(e)
    if args["steps"]:
        check("exactly quota genomes refined in every generation",
              all(sum(e["refined"] for e in g) == args["quota"] for g in by_gen.values()))
    strat = args["inherit"]
    if strat == "lamarck":
        inh = all(e["theta_post"] == e["theta_used"] for e in ev)
    else:
        inh = all(e["theta_post"] == e["theta_pre"] and e["genotype_hash_post"] == e["genotype_hash_pre"]
                  for e in ev)
    check(f"{strat}: inheritance invariant on every evaluation", inh, f"{len(ev)} evaluations")
    check("fitness == fit accuracy - lam * conns on every evaluation",
          all(e["fitness"] == e["fit_acc_post"] - e["penalty"] and e["penalty"] == args["lam"] * e["conns"]
              for e in ev))
    if args["max_conns"] is not None:
        check(f"every evaluated genome has <= {args['max_conns']} enabled connections",
              max(e["conns"] for e in ev) <= args["max_conns"])

    if (run_dir / "speciation.csv").exists():
        with (run_dir / "speciation.csv").open() as fh:
            rows = list(csv.DictReader(fh))
        if args["speciation"] == "adaptive":
            lo, hi = args["threshold_bounds"]
            check("adaptive: every committed partition within the band top and T within bounds",
                  all(int(r["species"]) <= args["species_band"][1] and lo <= float(r["threshold"]) <= hi
                      for r in rows), f"max {max(int(r['species']) for r in rows)} species")
        else:
            check("static: threshold never changed",
                  all(float(r["threshold"]) == float(rows[0]["threshold"]) for r in rows))
    else:
        check("speciation.csv present", False)

    saved = load("split.json")
    current = split_info(args["dataset"])
    check("fit / validation split identical to the one the run saved",
          saved["sha256"] == current["sha256"] and saved["val_idx"] == current["val_idx"])

    with (run_dir / "hall_of_fame.csv").open() as fh:
        hall = list(csv.DictReader(fh))
    pick = max(hall, key=lambda r: (float(r["val_acc"]), -int(r["conns"]),
                                    -int(r["generation"]), -int(r["genome_id"])))
    check("champion == hall-of-fame row chosen by the documented rule",
          (int(pick["generation"]), int(pick["genome_id"])) ==
          (sel["champion"]["generation"], sel["champion"]["genome_id"]))

    leaks = []
    for f in run_dir.iterdir():
        if f.suffix == ".json" and f.name != "run_meta.json":
            stack = [json.loads(f.read_text())]
            while stack:
                o = stack.pop()
                if isinstance(o, dict):
                    leaks += [k for k in o if re.search("held|test", k, re.I)]
                    stack += list(o.values())
                elif isinstance(o, list):
                    stack += o
        elif f.suffix == ".csv":
            leaks += [k for k in f.read_text().splitlines()[0].split(",") if re.search("held|test", k, re.I)]
    check("no held-out field in any run artifact", not leaks, str(leaks))
    return out


def main(argv: list[str]) -> int:
    if not argv:
        print(__doc__)
        return 2
    if argv[0] == "--prefix":
        ids = sorted(p.name for p in (HERE / "runs").iterdir()
                     if p.is_dir() and p.name.startswith(argv[1]))
    else:
        ids = argv
    failed_runs = 0
    for run_id in ids:
        results = audit(HERE / "runs" / run_id)
        bad = [r for r in results if not r[1]]
        meta = HERE / "runs" / run_id / "run_meta.json"
        commit = json.loads(meta.read_text())["git_commit"][:10] if meta.exists() else "?"
        print(f"audit {run_id} (commit {commit}): {len(results) - len(bad)}/{len(results)} checks pass")
        for name, ok, detail in results if bad or len(ids) == 1 else []:
            print(f"  [{'PASS' if ok else 'FAIL'}] {name}" + (f" — {detail}" if detail else ""))
        failed_runs += bool(bad)
    print(f"{len(ids)} runs audited, {failed_runs} with failures")
    return 1 if failed_runs or not ids else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
