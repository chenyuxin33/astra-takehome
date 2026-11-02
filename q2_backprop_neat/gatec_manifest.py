"""Gate C: build the frozen held-out manifest from validation artifacts only.

    python gatec_manifest.py            # writes heldout_manifest.json (refuses to overwrite)
    python gatec_manifest.py --check    # rebuilds it in memory; exits non-zero if it differs

Freezes, before any held-out data is read:
  * the 405 formal runs (A1 135, A3 180, A2 90): run id, group, dataset,
    strategy, seed, lam, cap, allocation, selection.json sha256, champion
    file / genome / theta hashes, fit and validation accuracy, size; every
    champion is verified through champion_io.load_champion;
  * the validation-only selections already frozen at 84ed696 (A1
    allocation, A3 capped arm and best single <= 6 network per dataset, the
    unconstrained comparators) — recomputed here and asserted equal;
  * the reporting rules applied by report_heldout.py;
  * sha256 of the code that will evaluate and report, the data recipe
    (datasets.py, its seed and test fraction) and the fit / validation
    split hashes;
  * the held-out access record (DISCLOSURE): no run artifact has a
    held-out field, which files name the held-out arrays, that no held-out
    result / failure / report file exists, and the one test-only access to
    the real held-out arrays before Gate C;
  * the single command that evaluates held-out.

Nothing here takes the held-out arrays or computes anything on them
(load_champion goes through splits.py, which discards them).

    python gatec_manifest.py --supersede-evidence   # rewrite the evidence of an existing manifest;
                                                    # membership, selections, rules and data must not change
"""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

MANIFEST = HERE / "heldout_manifest.json"
RESULTS = HERE / "heldout_results.json"
FAILURE = HERE / "heldout_failure.json"
REPORT = HERE / "heldout_report.json"
DISCLOSURE = {
    "test_only_overlap_check": (
        "From d8354d1 (2026-11-01) until the Gate C disclosure correction (the commit that adds this text), "
        "every run of test_q2.py called datasets.get_dataset('spiral') and bound the real held-out input "
        "and label arrays to assert that no held-out point appears in the train split and to print the held-out "
        "size. It computed no champion prediction and no performance metric. The check was removed from "
        "test_q2.py; the same assertion now runs once inside evaluate_heldout.py, after every "
        "pre-evaluation check and before any prediction."),
    "scaffold_generation": (
        "datasets.get_dataset (frozen scaffold, unchanged since d49f304) generates the whole dataset and "
        "returns all four arrays on every call; splits.py, used by every run, by load_champion and by the "
        "tests, keeps the train arrays and discards the held-out arrays without inspecting them. Avoiding "
        "that would require editing datasets.py, which the assignment forbids."),
    "influence": (
        "No champion predictions or held-out performance metrics were computed before Gate C, and held-out "
        "data did not influence training, hyperparameters, champion selection or reporting choices."),
}
COMMAND = "python evaluate_heldout.py"
CODE = ("datasets.py", "splits.py", "network.py", "refine.py", "champion_io.py", "capped_genome.py",
        "speciation.py", "shuffle.py", "main.py", "budget.py", "neat_config.ini",
        "evaluate_heldout.py", "report_heldout.py", "gatec_manifest.py", "analyze_a2.py")
DATASETS = ("xor", "spiral", "spiral3")
STRATS = ("baldwin", "lamarck")
LAMS = ("0", "0.001", "0.0028", "0.008", "0.023", "0.064")
ALLOCS = ("a10x100", "a50x100", "a50x20", "a200x05")
FROZEN_A3 = {        # analyze_a3.py at 84ed696 (validation only)
    "xor": {"capped_arm": "baldwin", "best_single_le6": "a3_lam0.008_a200x05_lamarck_xor_s3",
            "unconstrained_best_single": "a1_a200x05_lamarck_xor_s2"},
    "spiral": {"capped_arm": "lamarck", "best_single_le6": "a3_lam0.0028_a200x05_baldwin_spiral_s3",
               "unconstrained_best_single": "a1_a200x05_lamarck_spiral_s1"},
    "spiral3": {"capped_arm": "baldwin", "best_single_le6": "a3_cap6_a200x05_baldwin_spiral3_s2",
                "unconstrained_best_single": "a1_a200x05_lamarck_spiral3_s0"},
}
RULES = {
    "T1_headline": "per dataset, the single network = the best-validation champion among the A1 a200x05 runs "
                   "(both strategies, seeds 0-4; ties: fewer connections, strategy name, seed) = the A3 "
                   "'unconstrained best single'; report fit, validation and held-out accuracy (held-out with a "
                   "Wilson 95% interval over the held-out points), nodes, connections and budget; alongside, "
                   "held-out mean ± sample sd over seeds 0-4 for each a200x05 strategy",
    "T2_allocation": "every A1 arm (plain NEAT g30 and 4 allocations x 2 strategies) x dataset: held-out mean ± "
                     "sample sd over seeds 0-4 (n = 5), with the validation mean beside it; the settled "
                     "allocation stays a200x05 (validation rule, A1)",
    "T3_inheritance": "A2: H3 (held-out AL - AS) and H4 (held-out AL - AB) by analyze_a2.final_family "
                      "(direct tests of H0: delta <= 0.02, Holm over H3, H4) and AS - AB on held-out, combined "
                      "with the frozen H1 / H2 decisions in runs/a2_analysis.json by analyze_a2.verdict",
    "T4_frontier": "per dataset x strategy x lambda in {0, 0.001, 0.0028, 0.008, 0.023, 0.064} (lambda 0 = A1 "
                   "a200x05): held-out mean ± sample sd over seeds 0-4 and mean champion connections",
    "T5_le6": "per dataset: the frozen capped arm (held-out mean ± sd over seeds 0-4) and the frozen best single "
              "<= 6 network (held-out with Wilson 95% interval), beside the unconstrained comparators (lambda 0 "
              "a200x05 arm of the same strategy; the unconstrained best single network) and their differences",
    "no_changes": "after held-out is read, no champion, arm, hyperparameter, selection or analysis choice changes",
}


def sha(path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def formal_runs():
    """(run id, group, dataset, strategy, seed, lam, max_conns, allocation)."""
    out = []
    for ds in DATASETS:
        for seed in range(5):
            out.append((f"a1_plain_g30_{ds}_s{seed}", "a1", ds, "none", seed, "0", None, "plain_g30"))
            for alloc in ALLOCS:
                for strat in ("lamarck", "baldwin"):
                    out.append((f"a1_{alloc}_{strat}_{ds}_s{seed}", "a1", ds, strat, seed, "0", None, alloc))
            for strat in ("lamarck", "baldwin"):
                for lam in LAMS[1:]:
                    out.append((f"a3_lam{lam}_a200x05_{strat}_{ds}_s{seed}", "a3", ds, strat, seed, lam, None,
                                "a200x05"))
                out.append((f"a3_cap6_a200x05_{strat}_{ds}_s{seed}", "a3", ds, strat, seed, "0", 6, "a200x05"))
        for seed in range(200, 210):
            for strat in ("lamarck", "baldwin", "shuffled"):
                out.append((f"a2_adapt_{strat}_{ds}_s{seed}", "a2", ds, strat, seed, "0", None, "a200x05"))
    return out


def no_heldout_fields(run_dir: Path) -> list[str]:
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
    return leaks


def frozen_selections(runs: dict) -> dict:
    """Recompute the A3 <= 6 / unconstrained selections (analyze_a3 rules)."""
    out = {}
    for ds in DATASETS:
        def rid(lam, s, k):
            return f"a1_a200x05_{s}_{ds}_s{k}" if lam == "0" else f"a3_lam{lam}_a200x05_{s}_{ds}_s{k}"
        cap = {s: [runs[f"a3_cap6_a200x05_{s}_{ds}_s{k}"] for k in range(5)] for s in STRATS}
        mean = lambda xs, f: sum(x[f] for x in xs) / len(xs)   # noqa: E731
        arm = min(STRATS, key=lambda s: (-mean(cap[s], "val_acc"), mean(cap[s], "conns"), s))
        pool = [(r["val_acc"], -r["conns"], 0.0, 0, s, k, f"a3_cap6_a200x05_{s}_{ds}_s{k}")
                for s in STRATS for k in range(5) for r in [runs[f"a3_cap6_a200x05_{s}_{ds}_s{k}"]]]
        pool += [(r["val_acc"], -r["conns"], float(lam), 1, s, k, rid(lam, s, k))
                 for lam in LAMS for s in STRATS for k in range(5) for r in [runs[rid(lam, s, k)]]
                 if r["conns"] <= 6]
        best = min(pool, key=lambda t: (-t[0], -t[1], t[2], t[3], t[4], t[5]))[6]
        unc = [(r["val_acc"], -r["conns"], s, k, rid("0", s, k)) for s in STRATS for k in range(5)
               for r in [runs[rid("0", s, k)]]]
        unc_best = min(unc, key=lambda t: (-t[0], -t[1], t[2], t[3]))[4]
        out[ds] = {"capped_arm": arm, "best_single_le6": best, "unconstrained_best_single": unc_best}
    return out


def build(runs_dir: Path = HERE / "runs", run_list=None, verify=True) -> dict:
    from champion_io import load_champion
    from splits import split_info
    import datasets as D
    formal = run_list is None
    run_list = formal_runs() if formal else run_list
    runs, problems = {}, []
    for run_id, group, ds, strat, seed, lam, cap, alloc in run_list:
        d = runs_dir / run_id
        if (d / "failure.json").exists() or not (d / "selection.json").exists():
            problems.append(f"{run_id}: no successful champion")
            continue
        sel = json.loads((d / "selection.json").read_text())
        if verify:
            load_champion(d)                     # every hash, theta, fit / val accuracy
        leaks = no_heldout_fields(d)
        if leaks:
            problems.append(f"{run_id}: held-out fields {leaks}")
        c = sel["champion"]
        runs[run_id] = {"group": group, "dataset": ds, "strategy": strat, "seed": seed, "lam": lam,
                        "max_conns": cap, "allocation": alloc, "selection_sha256": sha(d / "selection.json"),
                        "files": sel["files"], "champion_genome_hash": sel["champion_genome_hash"],
                        "theta_hash": sel["theta_hash"], "fit_acc": c["fit_acc"], "val_acc": c["val_acc"],
                        "conns": c["conns"], "nodes": c["nodes"], "generation": c["generation"],
                        "genome_id": c["genome_id"], "budget": sel["budget"]}
    if problems:
        raise SystemExit("manifest refused:\n  " + "\n  ".join(problems))
    named = sorted(p.name for p in HERE.glob("*.py")
                   if re.search(r"\b[Xy]_test\b|\b[Xy]_te\b", p.read_text()))
    manifest = {
        "status": "frozen before held-out evaluation",
        "command": COMMAND,
        "code_sha256": {f: sha(HERE / f) for f in CODE},
        "data": {"datasets_py_sha256": sha(HERE / "datasets.py"), "seed": D.SEED,
                 "test_fraction": D.TEST_FRACTION, "n_per_class": D.N_PER_CLASS,
                 "heldout_points": int(2 * D.N_PER_CLASS * D.TEST_FRACTION),
                 "fit_val": {ds: split_info(ds)["sha256"] for ds in DATASETS}},
        "runs": runs,
        "counts": {g: sum(r["group"] == g for r in runs.values()) for g in ("a1", "a3", "a2")},
        "rules": RULES,
        "heldout_access_evidence": {"run_artifacts_with_heldout_fields": 0,
                                    "files_naming_heldout_arrays": named,
                                    "heldout_results_exists": RESULTS.exists(),
                                    "heldout_failure_exists": FAILURE.exists(),
                                    "heldout_report_exists": REPORT.exists(),
                                    "disclosure": DISCLOSURE},
    }
    if formal:
        ids = [r[0] for r in run_list]
        if len(ids) != 405 or len(set(ids)) != 405 or len(runs) != 405:
            raise SystemExit(f"expected 405 unique formal run ids, got {len(ids)} ids / {len(set(ids))} unique")
        sels = frozen_selections(runs)
        if sels != FROZEN_A3:
            raise SystemExit(f"recomputed selections differ from the frozen ones: {sels}")
        manifest["selections"] = {"a1_allocation": "a200x05", **sels}
    return manifest


def dumps(m) -> str:
    return json.dumps(m, indent=1, sort_keys=True) + "\n"


FROZEN_KEYS = ("runs", "counts", "selections", "rules", "data", "command")


def supersede_evidence(path: Path = MANIFEST, built=None) -> dict:
    """A rebuilt manifest that replaces only the evidence (and the code hashes
    of the corrected files); refuses if membership, selections, rules, data or
    the command would change, or if held-out has been evaluated."""
    old = json.loads(path.read_text())
    new = built if built is not None else build()
    changed = [k for k in FROZEN_KEYS if old.get(k) != new.get(k)]
    if changed:
        raise SystemExit(f"refused: {changed} would change; only the evidence may be superseded")
    ev = new.get("heldout_access_evidence", {})
    if any(ev.get(k) for k in ("heldout_results_exists", "heldout_failure_exists", "heldout_report_exists")):
        raise SystemExit("refused: held-out has already been evaluated")
    new["supersedes"] = {"manifest_sha256": sha(path), "reason": (
        "correct the held-out access record: the earlier evidence did not disclose the test-only "
        "overlap check that loaded the real held-out arrays (see heldout_access_evidence.disclosure); "
        "membership, selections, rules and data are unchanged")}
    return new


def main(argv) -> int:
    if "--supersede-evidence" in argv:
        new = supersede_evidence()
        MANIFEST.write_text(dumps(new))
        print(f"rewrote the evidence of {MANIFEST.name}; {new['counts']}; superseded sha256 "
              f"{new['supersedes']['manifest_sha256'][:12]}")
        return 0
    if "--check" in argv:
        rebuilt = build()
        old = json.loads(MANIFEST.read_text()) if MANIFEST.exists() else None
        if old and "supersedes" in old:
            rebuilt["supersedes"] = old["supersedes"]
        same = old is not None and MANIFEST.read_text() == dumps(rebuilt)
        print(f"{MANIFEST.name} == a fresh rebuild: {same}")
        return 0 if same else 1
    if MANIFEST.exists():
        print(f"{MANIFEST} exists — not overwritten", file=sys.stderr)
        return 2
    m = build()
    ev = m["heldout_access_evidence"]
    if ev["heldout_results_exists"] or ev["heldout_failure_exists"] or ev["heldout_report_exists"]:
        print("a held-out result, failure or report exists — refusing to freeze a manifest after held-out",
              file=sys.stderr)
        return 2
    MANIFEST.write_text(dumps(m))
    print(f"wrote {MANIFEST}: {m['counts']}; selections {json.dumps(m['selections'])}")
    head = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=HERE, capture_output=True,
                          text=True).stdout.strip()
    print(f"built at HEAD {head}; commit it before running: {COMMAND}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
