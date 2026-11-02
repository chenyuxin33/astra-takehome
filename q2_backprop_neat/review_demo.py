"""Q2 human-review demo: a read-only walk through the invariants behind the report.

    python review_demo.py                 # writes to a new temporary directory, printed at the end
    python review_demo.py --out DIR       # DIR must not exist yet

About a minute at most (a few seconds here). It never trains or selects a champion, never writes under
runs/, and never takes the held-out split: the only held-out numbers shown
are quoted from the committed heldout_report.json.

  1. a fixed, seeded genome: fit loss / accuracy before and after a few
     charged gradient steps (the production refine())
  2. parameter hashes before refinement, after refinement, and after
     Lamarckian / Baldwinian inheritance
  3. Lamarckian write-back vs Baldwinian non-write-back, checked by the
     production invariant and by an independent comparison
  4. the charged step count == the requested steps == the Adam updates counted
  5. one frozen champion: decision boundary, enabled connections, penalty
     components, and fitness == fit accuracy - lam * conns as recorded
  6. intentional failures that must fail visibly: an allocation over the
     budget, a refinement the budget cannot afford, a Baldwinian that writes
     back, a tampered champion file
  7. the frozen headline champions: load_champion's hash checks and
     recomputed validation accuracy, the audit of their runs, and the frozen
     held-out numbers quoted with their sources

Exits non-zero if any check fails or a required artifact is missing, and
writes review_summary.md mapping every result to its artifact.
"""

from __future__ import annotations

import argparse
import contextlib
import copy
import io
import json
import random
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import neat
import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import main as M  # noqa: E402
import refine as R  # noqa: E402
from budget import StepBudget  # noqa: E402
from capped_genome import enabled_count, make_config  # noqa: E402
from champion_io import ChampionMismatch, genome_hash, load_champion, run_config, theta_hash  # noqa: E402
from network import GenomeNetwork, complexity  # noqa: E402
from splits import fit_val  # noqa: E402
from viz import plot_boundary  # noqa: E402

DEMO_SEED = 7                       # diagnostic seed: no formal or pilot run uses it
STEPS = 20
LR = 0.1
PENALTY_RUN = "a3_lam0.0028_a200x05_baldwin_spiral_s3"     # the frozen best single <= 6 network on spiral
REQUIRED = ("heldout_manifest.json", "heldout_results.json", "heldout_report.json", "runs/a2_analysis.json",
            "report.md", "figures/boundaries.png", "neat_config.ini")
rows: list[tuple[str, bool, str, str]] = []


def check(name, ok, artifact, detail=""):
    rows.append((name, bool(ok), artifact, detail))
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}" + (f" — {detail}" if detail else ""))
    return bool(ok)


def expect_failure(name, fn, exc_type, artifact):
    try:
        fn()
    except exc_type as e:
        return check(f"{name}: fails visibly", True, artifact, f"{type(e).__name__}: {str(e)[:90]}")
    except Exception as e:                      # a different error is not the expected one
        return check(f"{name}: fails visibly", False, artifact, f"unexpected {type(e).__name__}: {e}")
    return check(f"{name}: fails visibly", False, artifact, "no error raised")


def git(*a):
    return subprocess.run(["git", *a], cwd=HERE, capture_output=True, text=True).stdout.strip()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default=None, help="new directory for the demo's outputs")
    args = ap.parse_args(argv)
    out = Path(args.out) if args.out else Path(tempfile.mkdtemp(prefix="q2_review_"))
    if args.out:
        if out.exists():
            print(f"{out} exists — choose a new directory", file=sys.stderr)
            return 2
        out.mkdir(parents=True)

    missing = [f for f in REQUIRED if not (HERE / f).exists()]
    manifest = json.loads((HERE / "heldout_manifest.json").read_text()) if not missing else {}
    report = json.loads((HERE / "heldout_report.json").read_text()) if not missing else {}
    print("Q2 review demo")
    print(f"  git commit {git('rev-parse', 'HEAD')[:12]}, tracked Q2 changes: "
          f"{'none' if not git('status', '--porcelain', '--', '.', ':!*.pyc') else 'yes'}")
    print(f"  config neat_config.ini, demo seed {DEMO_SEED}, {STEPS} steps at lr {LR}; output {out}")
    print(f"  command: python review_demo.py{' --out ' + str(out) if args.out else ''}")
    if not check("required artifacts present", not missing, ", ".join(REQUIRED), f"missing {missing}" if missing else ""):
        return finish(out, 1)

    # 1-4: a fixed genome through refinement and both inheritance rules
    print("\n1-4  refinement and inheritance on a fixed, seeded genome (spiral fit set)")
    config = make_config(HERE / "neat_config.ini")
    config.genome_config.innovation_tracker = neat.InnovationTracker()
    random.seed(DEMO_SEED)
    genome = config.genome_type(0)
    genome.configure_new(config.genome_config)
    for _ in range(12):
        genome.mutate(config.genome_config)
    X, y, _, _ = fit_val("spiral")
    net = GenomeNetwork(genome, config)
    theta_pre = net.get_params()
    loss_pre, acc_pre = R.loss(net, theta_pre, X, y), net.accuracy(X, y)
    hash_genome_pre = genome_hash(genome)

    calls = []
    real = R.loss_and_grad

    def counted(*a, **k):
        calls.append(1)
        return real(*a, **k)

    budget = StepBudget(1_000)
    budget.charge(STEPS)                         # charged before refining, as in main.py
    R.loss_and_grad = counted
    try:
        lo, hi = R.param_bounds(net, config.genome_config)
        theta_used, _ = R.refine(net, X, y, STEPS, LR, lo, hi)
    finally:
        R.loss_and_grad = real
    net.set_params(theta_used)
    loss_post, acc_post = R.loss(net, theta_used, X, y), net.accuracy(X, y)
    print(f"     genome: {len(genome.nodes)} nodes, {enabled_count(genome)} enabled connections, "
          f"{net.n_params} parameters")
    print(f"     fit loss {loss_pre:.4f} -> {loss_post:.4f}; fit accuracy {acc_pre:.3f} -> {acc_post:.3f}")
    check("refinement lowers the fit-set loss", loss_post < loss_pre, "refine.py",
          f"{loss_pre:.4f} -> {loss_post:.4f}")
    check("charged steps == requested steps == Adam updates counted", budget.spent == STEPS == len(calls),
          "budget.py, refine.py", f"charged {budget.spent}, requested {STEPS}, counted {len(calls)}")

    lam_g, bal_g = copy.deepcopy(genome), copy.deepcopy(genome)
    M.apply_inheritance("lamarck", net, lam_g)
    M.apply_inheritance("baldwin", net, bal_g)
    h_lam = M.check_inheritance("lamarck", lam_g, config, hash_genome_pre, theta_pre, theta_used)
    h_bal = M.check_inheritance("baldwin", bal_g, config, hash_genome_pre, theta_pre, theta_used)
    print(f"     theta hash before refinement {theta_hash(theta_pre)[:12]}, after {theta_hash(theta_used)[:12]}")
    print(f"     after inheritance: lamarck {h_lam[:12]} (genome {genome_hash(lam_g)[:12]}), "
          f"baldwin {h_bal[:12]} (genome {genome_hash(bal_g)[:12]}; before {hash_genome_pre[:12]})")
    check("Lamarckian: genome now carries the refined theta (production check + direct comparison)",
          h_lam == theta_hash(theta_used) and np.array_equal(GenomeNetwork(lam_g, config).get_params(), theta_used),
          "main.py check_inheritance")
    check("Baldwinian: genome unchanged, still the unrefined theta (production check + direct comparison)",
          h_bal == theta_hash(theta_pre) and genome_hash(bal_g) == hash_genome_pre
          and np.array_equal(GenomeNetwork(bal_g, config).get_params(), theta_pre), "main.py check_inheritance")
    check("the two inheritance rules leave different genomes", genome_hash(lam_g) != genome_hash(bal_g),
          "main.py apply_inheritance")

    # 5: one frozen champion, its boundary and penalty components
    print(f"\n5    frozen champion {PENALTY_RUN}")
    rd = HERE / "runs" / PENALTY_RUN
    champ, theta, sel = load_champion(rd)
    nodes, conns = complexity(champ)
    c = sel["champion"]
    lam = sel["lam"]
    print(f"     {nodes} nodes, {conns} enabled connections; lam {lam}; penalty lam*conns = {lam * conns:.4f}; "
          f"fit acc {c['fit_acc']:.4f} - penalty = fitness {c['fit_acc'] - lam * conns:.4f} (recorded {c['fitness']:.4f})")
    check("champion: enabled connections, penalty and fitness agree with selection.json",
          conns == c["conns"] and c["penalty"] == lam * conns and c["fitness"] == c["fit_acc"] - c["penalty"],
          f"runs/{PENALTY_RUN}/selection.json")
    _, _, Xv, yv = fit_val("spiral")
    png = plot_boundary(GenomeNetwork(champ, run_config(rd)).predict, Xv, yv,
                        title=f"{PENALTY_RUN}\nvalidation points; {conns} conns, penalty {lam * conns:.4f}",
                        out=str(out / "boundary_demo.png"))
    check("decision boundary rendered (validation points only)", Path(png).stat().st_size > 0, png)

    # 6: intentional failures
    print("\n6    intentional failures (each must fail visibly)")
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        code = M.main(["--dataset", "xor", "--inherit", "lamarck", "--steps", "200", "--refine-fraction", "0.05",
                       "--generations", "31", "--runs-dir", str(out / "runs"), "--run-id", "over", "--quiet"])
    check("an allocation over 30,000 steps is refused before starting: fails visibly", code == 2
          and not (out / "runs" / "over").exists(), "main.py", f"exit {code}, no run directory")
    cfg = make_config(HERE / "neat_config.ini")
    pop = neat.Population(cfg, seed=DEMO_SEED)
    evo = M.Evolution(cfg, X, y, strategy="lamarck", steps=200, quota=5, budget=StepBudget(150), lr=LR)
    expect_failure("a refinement the budget cannot afford (150 left, 200 needed)",
                   lambda: evo.evaluate(list(pop.population.items()), cfg), M.RunFailure, "main.py Evolution.evaluate")
    broken = copy.deepcopy(genome)
    net.write_back(broken)                       # a 'Baldwinian' that writes back
    expect_failure("a Baldwinian evaluation that wrote the refined theta back",
                   lambda: M.check_inheritance("baldwin", broken, config, hash_genome_pre, theta_pre, theta_used),
                   M.RunFailure, "main.py check_inheritance (exit 6 in a run)")
    tampered = out / "tampered_run"
    shutil.copytree(rd, tampered, ignore=shutil.ignore_patterns("evaluations.jsonl.gz"))
    t = np.load(tampered / "champion_theta.npy")
    t[0] += 1e-9
    np.save(tampered / "champion_theta.npy", t)
    expect_failure("a champion whose theta file was altered by 1e-9", lambda: load_champion(tampered),
                   ChampionMismatch, "champion_io.load_champion")

    # 7: the frozen headline champions
    print("\n7    frozen headline champions (validation recomputed; held-out quoted, not recomputed)")
    for ds, sels in manifest["selections"].items():
        if ds == "a1_allocation":
            continue
        rid = sels["unconstrained_best_single"]
        g, _, s = load_champion(HERE / "runs" / rid)
        _, _, Xv, yv = fit_val(ds)
        val = GenomeNetwork(g, run_config(HERE / "runs" / rid)).accuracy(Xv, yv)
        h = report["T1"][ds]["single"]
        audit = subprocess.run([sys.executable, "audit_run.py", rid], cwd=HERE, capture_output=True, text=True)
        print(f"     {ds:7} {rid}: champion hash {s['champion_genome_hash'][:12]}, validation {val:.3f} "
              f"(recorded {s['champion']['val_acc']:.3f}); held-out {h['heldout_acc']:.3f} "
              f"[{h['wilson95'][0]:.3f}, {h['wilson95'][1]:.3f}] from heldout_report.json")
        check(f"{ds}: hashes verify, recomputed validation == recorded, run audit passes",
              val == s["champion"]["val_acc"] and audit.returncode == 0
              and manifest["runs"][rid]["champion_genome_hash"] == s["champion_genome_hash"],
              f"runs/{rid}, heldout_manifest.json", audit.stdout.strip().splitlines()[-1])
    return finish(out, 0 if all(r[1] for r in rows) else 1)


def finish(out: Path, code: int) -> int:
    lines = ["# Q2 review demo: summary", "",
             f"Commit `{git('rev-parse', 'HEAD')[:12]}`; command `python review_demo.py`; demo seed {DEMO_SEED}. "
             f"Status: **{'all checks passed' if code == 0 else 'FAILED'}**.", "",
             "| check | result | artifact / code | detail |", "|---|---|---|---|"]
    lines += [f"| {n} | {'PASS' if ok else 'FAIL'} | `{a}` | {d.replace('|', '/')} |" for n, ok, a, d in rows]
    lines += ["", "## What this demo does not prove", "",
              "- That the formal runs were produced by this code. It checks hashes, recorded accuracies and the "
              "audit of three runs; `audit_run.py --prefix a1_|a3_|a2_` and `gatec_manifest.py --check` cover all "
              "405.",
              "- Anything about held-out performance. The held-out numbers are quoted from the committed "
              "`heldout_report.json`; the demo never takes the held-out split.",
              "- That refinement helps evolution in general. Step 1 shows that 20 steps lower one genome's loss.",
              "- The A2 mechanism conclusions; see `runs/a2_analysis.json` and `A2_PREREGISTRATION.md`.",
              "- That the intentional failures cover every failure mode; they show four of them fail loudly."]
    (out / "review_summary.md").write_text("\n".join(lines) + "\n")
    print(f"\n{sum(r[1] for r in rows)}/{len(rows)} checks passed; outputs in {out} "
          f"(review_summary.md, boundary_demo.png); remove with: rm -r {out}")
    return code


if __name__ == "__main__":
    raise SystemExit(main())
