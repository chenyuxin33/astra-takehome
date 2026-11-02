"""Audit Q2 runs against the run invariants.

    python audit_run.py a1_a10x100_lamarck_xor_s0 [more run ids ...]
    python audit_run.py --prefix pilot2b_          # every run dir with that prefix
    python audit_run.py --expect-static-crash --prefix a2_

Reads only the run's own artifacts, re-derives each quantity with its own
parsing, and exits non-zero if any check fails. Read-only; computes nothing
on held-out data (it uses fit / validation only, through champion_io and
splits.py, which discards the held-out part).

--inherit shuffled runs are checked without shuffle.py: on every refined
evaluation the logged theta_used values must hash to theta_used, each
logged permutation must be a permutation of its group with no fixed point
(group size >= 2) or the identity (size 0 or 1), and the values permuted
groupwise must hash to theta_post == theta_inherited.

--expect-static-crash: a static-speciation run that stopped in
neat-python's reproduction with the spawn conflict ("Configuration
conflict: population size ...") is an outcome of A2, not an error. Such a
run passes if its failure record is complete and consistent: exit code 1,
no champion files, spend <= 30,000 and == the re-summed log, generations
logged < planned, the last speciation more species than the population can
spawn, a constant threshold, and the inheritance invariant on every logged
evaluation. Every other failure still fails the audit.
"""

from __future__ import annotations

import configparser
import csv
import gzip
import hashlib
import json
import re
import subprocess
import sys
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import numpy as np  # noqa: E402

from champion_io import ChampionMismatch, load_champion  # noqa: E402
from splits import split_info  # noqa: E402

BUDGET = 30_000
PROTECTED = ("q2_backprop_neat/", "q1_slimevolley/budget.py", "q3_v3/evo/budget.py")
STATIC_CRASH = "RuntimeError: Configuration conflict: population size"
CHAMPION_FILES = ("champion.pkl", "champion_genotype.pkl", "champion_theta.npy",
                  "selection.json", "hall_of_fame.csv")


def _sha(values) -> str:
    return hashlib.sha256(np.ascontiguousarray(values, dtype=float).tobytes()).hexdigest()


def shuffle_problems(ev) -> list[str]:
    """Independent recheck of every shuffled evaluation (no shuffle.py)."""
    bad = []
    for e in ev:
        where = f"gen {e['generation']} genome {e['genome_id']}"
        sh = e.get("shuffle", "absent")
        if not e["refined"]:
            if sh is not None or e["theta_post"] != e["theta_pre"] or \
                    e["genotype_hash_post"] != e["genotype_hash_pre"]:
                bad.append(f"{where}: unrefined genome changed or carries a shuffle")
            continue
        if sh in (None, "absent") or e.get("theta_used_values") is None:
            bad.append(f"{where}: refined but no shuffle record")
            continue
        used = np.array(e["theta_used_values"], dtype=float)
        k, m = sh["n_weights"], sh["n_biases"]
        if _sha(used) != e["theta_used"] or k + m != len(used):
            bad.append(f"{where}: logged theta_used values do not match their hash / group sizes")
            continue
        pw, pb = list(sh["perm_weights"]), list(sh["perm_biases"])
        for name, p, n in (("weight", pw, k), ("bias", pb, m)):
            if sorted(p) != list(range(n)):
                bad.append(f"{where}: {name} permutation is not a permutation of its group")
            elif n >= 2 and any(p[i] == i for i in range(n)):
                bad.append(f"{where}: {name} permutation has a fixed point")
        written = np.concatenate([used[:k][pw], used[k:][pb]]) if len(used) else used
        if _sha(written) != e["theta_post"] or e["theta_post"] != e["theta_inherited"]:
            bad.append(f"{where}: theta_post != the logged permutation of theta_used")
        moved = sum(p[i] != i for p in (pw, pb) for i in range(len(p)))
        if moved != sh["positions_moved"] or sh["nontrivial"] != (k >= 2 or m >= 2):
            bad.append(f"{where}: positions_moved / nontrivial inconsistent with the permutations")
    return bad


def inheritance_ok(strat, ev):
    if strat == "lamarck":
        return all(e["theta_post"] == e["theta_used"] for e in ev), ""
    if strat == "shuffled":
        bad = shuffle_problems(ev)
        return not bad, "; ".join(bad[:3])
    return all(e["theta_post"] == e["theta_pre"] and e["genotype_hash_post"] == e["genotype_hash_pre"]
               for e in ev), ""


def audit_static_crash(run_dir, args, budget, fail, check) -> None:
    """The failure record of an expected static-speciation crash."""
    check("failure classified as a static speciation crash (exit 1, neat's spawn conflict)",
          args["speciation"] == "static" and fail.get("exit_code") == 1
          and fail.get("reason", "").startswith(STATIC_CRASH), fail.get("reason", "")[:100])
    present = [f for f in CHAMPION_FILES if (run_dir / f).exists()]
    check("no champion, selection or hall-of-fame file", not present, str(present))
    with gzip.open(run_dir / "evaluations.jsonl.gz", "rt", encoding="utf-8") as fh:
        ev = [json.loads(l) for l in fh]
    with (run_dir / "speciation.csv").open() as fh:
        rows = list(csv.DictReader(fh))
    gens = {e["generation"] for e in ev}
    logged = sum(e["steps"] for e in ev)
    check("spent <= 30,000 and == per-generation == re-summed log; fewer generations than planned",
          budget["spent"] <= BUDGET and budget["spent"] == sum(budget["per_generation"]) == logged
          and len(gens) < args["generations_planned"],
          f"{budget['spent']:,} spent over {len(gens)} of {args['generations_planned']} generations")
    cp = configparser.ConfigParser()
    cp.read(run_dir / "neat_config.ini")
    rc = cp["DefaultReproduction"]                 # neat-python defaults: elitism 0, min size 1
    min_size = max(int(rc.get("elitism", "0")), int(rc.get("min_species_size", "1")))
    check("the last committed partition has more species than the population can spawn",
          rows and int(rows[-1]["species"]) * min_size > args["pop_size"]
          and all(float(r["threshold"]) == float(rows[0]["threshold"]) for r in rows),
          f"{rows[-1]['species'] if rows else '?'} species at the end")
    ok, detail = inheritance_ok(args["inherit"], ev)
    check(f"{args['inherit']}: inheritance invariant on every logged evaluation", ok,
          detail or f"{len(ev)} evaluations")


def audit(run_dir: Path, expect_static_crash: bool = False) -> list[tuple[str, bool, str]]:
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
    if fail is not None and expect_static_crash and args.get("speciation") == "static":
        audit_static_crash(run_dir, args, budget, fail, check)
        return out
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
    inh, detail = inheritance_ok(strat, ev)
    check(f"{strat}: inheritance invariant on every evaluation", inh, detail or f"{len(ev)} evaluations")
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
    expect = argv[0] == "--expect-static-crash"
    argv = argv[1:] if expect else argv
    if argv and argv[0] == "--prefix":
        ids = sorted(p.name for p in (HERE / "runs").iterdir()
                     if p.is_dir() and p.name.startswith(argv[1]))
    else:
        ids = argv
    failed_runs, crashes = 0, 0
    for run_id in ids:
        results = audit(HERE / "runs" / run_id, expect)
        bad = [r for r in results if not r[1]]
        meta = HERE / "runs" / run_id / "run_meta.json"
        commit = json.loads(meta.read_text())["git_commit"][:10] if meta.exists() else "?"
        print(f"audit {run_id} (commit {commit}): {len(results) - len(bad)}/{len(results)} checks pass")
        for name, ok, detail in results if bad or len(ids) == 1 else []:
            print(f"  [{'PASS' if ok else 'FAIL'}] {name}" + (f" — {detail}" if detail else ""))
        failed_runs += bool(bad)
        crashes += any(r[0].startswith("failure classified") and r[1] for r in results)
    print(f"{len(ids)} runs audited, {failed_runs} with failures"
          + (f", {crashes} expected static crashes with a complete record" if expect else ""))
    return 1 if failed_runs or not ids else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
