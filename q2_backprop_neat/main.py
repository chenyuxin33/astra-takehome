"""Evolve a classifier for one of the 2-D problems with backprop-NEAT.

    python main.py --dataset spiral --inherit lamarck --steps 10 --refine-fraction 1.0
    python main.py --dataset spiral --inherit baldwin --steps 50 --refine-fraction 0.2
    python main.py --dataset spiral --inherit none --steps 0 --generations 30   # plain NEAT
    python main.py --dataset spiral --inherit shuffled --steps 200 --refine-fraction 0.05

You have a fixed budget of gradient steps per run (see budget.py). Generations
are DERIVED from your allocation so every run costs the same total compute:

    --steps            gradient steps per refined genome
    --refine-fraction  what share of the population you refine (1.0 = all)

Each generation: every genome is scored unrefined on the fit set (a forward
pass, no gradient steps); exactly quota = round(pop_size * fraction) genomes
are refined for --steps full-batch Adam updates (refine.py), each charged to
the budget. A successful run spends exactly quota * steps * generations.

Ranking rules (fixed; test_q2.py checks each one):
    refinement choice  unrefined fit accuracy desc, unrefined fit loss asc, id asc
    NEAT fitness       fit accuracy of the parameters used - lam * enabled conns
                       (no loss tie-break: NEAT sees exactly this scalar)
    hall of fame       fitness desc, generation asc, genome id asc; one entry
                       per distinct (genotype, theta)
    champion           validation accuracy desc, conns asc, generation asc, id asc

--inherit says what happens to refined weights:
    lamarck   written back into the genome, so offspring inherit them
    baldwin   discarded; only the fitness they earned is kept
    shuffled  the A2 alignment control: fitness is earned with the refined
              weights exactly as under lamarck, but what is written back is
              a derangement of them within the weight group and within the
              bias group (shuffle.py); unrefined genomes are left as they are
    none      no refinement at all (plain NEAT; requires --steps 0)

Every evaluation is frozen as an immutable snapshot (genotype as inherited,
theta used, losses, accuracies, hashes); the hall of fame holds the top
--hall-size snapshots by fitness, and the champion is the hall snapshot with
the best VALIDATION accuracy (splits.py). Nothing here uses the held-out split:
splits.fit_val returns fit / validation only (datasets.get_dataset generates the
whole dataset; splits.py discards the held-out part).

Writes to runs/<run-id>/ (which must not exist yet):
    args.json, run_meta.json, split.json, neat_config.ini
    evaluations.jsonl.gz  one line per evaluation, with pre/used/post hashes
                          (gzip, mtime 0, so identical runs give identical bytes)
    fitness_history.csv   per generation: fitness, raw accuracy, penalty, size, steps
    budget.json           budget.summary() and per-generation spend
    speciation.csv        per speciation: threshold, species counts, weights, distances
    hall_of_fame.csv      the snapshots selection chose from
    champion.pkl, champion_genotype.pkl, champion_theta.npy, selection.json
or, if anything fails, failure.json and no champion files.

Exit codes: 0 ok, 2 refused to start, 3 budget, 4 connection cap violated,
5 no valid champion, 6 inheritance invariant violated, 7 non-finite
parameters, 8 planned allocation not met, 9 species partition outside the
band or unsafe for reproduction, 10 speciation dry run disagreed with
neat-python, 1 unexpected error (failure.json is
written, then it re-raises).
"""

from __future__ import annotations

import argparse
import copy
import csv
import gzip
import io
import json
import os
import platform
import shutil
import statistics
import subprocess
import sys
import traceback
from dataclasses import dataclass
from importlib import metadata
from pathlib import Path

import neat
import numpy as np

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))

from budget import DEFAULT_BUDGET, StepBudget, plan  # noqa: E402
from capped_genome import CappedGenome, enabled_count, make_config  # noqa: E402
from champion_io import genome_hash, theta_hash, write_champion  # noqa: E402
from datasets import DATASETS  # noqa: E402
from network import GenomeNetwork, complexity  # noqa: E402
from refine import loss, param_bounds, refine  # noqa: E402
from shuffle import ShuffleFailure, shuffle_violation, shuffled_writeback  # noqa: E402
from speciation import (LoggedSpeciesSet, SpeciationFailure, SpeciesSafety,  # noqa: E402
                        configure, safe_limit)
from splits import fit_val, split_info  # noqa: E402


class RunFailure(RuntimeError):
    def __init__(self, code: int, reason: str):
        super().__init__(reason)
        self.code = code


@dataclass(frozen=True)
class EvalSnapshot:
    """One evaluation, frozen. Never looked up again by genome id."""
    generation: int
    genome_id: int
    genotype: object           # deepcopy of the genome as inherited
    theta_pre: np.ndarray
    theta_used: np.ndarray     # = theta_pre when not refined
    steps: int
    fit_loss_pre: float
    fit_acc_pre: float
    fit_loss_post: float
    fit_acc_post: float
    fitness: float
    penalty: float
    lam: float
    conns: int
    nodes: int
    genotype_hash: str
    theta_hash: str


def _frozen(a: np.ndarray) -> np.ndarray:
    a = np.array(a, dtype=float, copy=True)
    a.setflags(write=False)
    return a


def apply_inheritance(strategy: str, net: GenomeNetwork, genome) -> None:
    """What becomes of the refined weights (net holds theta_used)."""
    if strategy == "lamarck":
        net.write_back(genome)


def shuffled_inheritance(net: GenomeNetwork, genome, key, X, y):
    """--inherit shuffled, for a refined genome (net holds theta_used): write a
    within-group derangement of theta_used into the genome. Returns
    (theta written, shuffle record, fit accuracy of the theta written)."""
    theta_used = net.get_params()
    try:
        theta_inh, info = shuffled_writeback(theta_used, len(net.weights), key)
    except ShuffleFailure as e:
        raise RunFailure(6, f"shuffled: genome {genome.key}: {e}") from e
    why = shuffle_violation(theta_used, theta_inh, info)
    if why:
        raise RunFailure(6, f"shuffled: genome {genome.key}: {why}")
    inh = copy.copy(net)                 # set_params replaces the arrays; net keeps theta_used
    inh.set_params(theta_inh)
    inh.write_back(genome)
    return theta_inh, info, inh.accuracy(X, y)


def check_inheritance(strategy, genome, config, hash_pre, theta_pre, theta_used) -> str:
    """The semantic invariant, checked on every evaluation. Returns the
    post-evaluation theta hash. For shuffled, theta_used is the theta that
    was written back (the shuffled one for a refined genome)."""
    post = GenomeNetwork(genome, config).get_params()
    if strategy in ("lamarck", "shuffled"):
        if not np.array_equal(post, theta_used):
            raise RunFailure(6, f"{strategy}: genome {genome.key} params after evaluation "
                                f"!= the {'refined' if strategy == 'lamarck' else 'shuffled'} theta")
    else:
        if genome_hash(genome) != hash_pre or not np.array_equal(post, theta_pre):
            raise RunFailure(6, f"{strategy}: genome {genome.key} changed during evaluation")
    return theta_hash(post)


class Evolution:
    """Evaluates generations, charges the budget, keeps snapshots."""

    def __init__(self, config, X_fit, y_fit, *, strategy, steps, quota, budget,
                 lam=0.0, lr=0.05, max_conns=None, hall_size=10,
                 log_fh=None, keep_all=False, run_seed=0):
        self.config, self.X, self.y = config, X_fit, y_fit
        self.strategy, self.steps, self.quota = strategy, steps, quota
        self.budget, self.lam, self.lr = budget, lam, lr
        self.max_conns, self.hall_size = max_conns, hall_size
        self.log_fh, self.keep_all = log_fh, keep_all
        self.run_seed = run_seed
        self.generation = 0
        self.history: list[dict] = []
        self.hall: list[EvalSnapshot] = []
        self.snapshots: list[EvalSnapshot] = []
        self.eligible_steps = 0
        self.logged_steps = 0

    def evaluate(self, genomes, config) -> None:
        gc = config.genome_config
        rows = []
        for gid, genome in genomes:
            conns = enabled_count(genome)
            if self.max_conns is not None and conns > self.max_conns:
                raise RunFailure(4, f"genome {gid} has {conns} enabled connections "
                                    f"> cap {self.max_conns}")
            net = GenomeNetwork(genome, config)
            theta_pre = net.get_params()
            rows.append(dict(gid=gid, genome=genome, net=net, conns=conns,
                             genotype=copy.deepcopy(genome), hash_pre=genome_hash(genome),
                             theta_pre=theta_pre, acc_pre=net.accuracy(self.X, self.y),
                             loss_pre=loss(net, theta_pre, self.X, self.y)))

        # who gets refined: best unrefined fit-set accuracy, then loss, then id
        if self.steps and len(rows) < self.quota:
            raise RunFailure(8, f"generation {self.generation}: {len(rows)} genomes reached "
                                f"evaluation, fewer than the refinement quota {self.quota}")
        ranked = sorted(rows, key=lambda r: (-r["acc_pre"], r["loss_pre"], r["gid"]))
        chosen = {r["gid"] for r in ranked[:self.quota]} if self.steps else set()

        gen_steps, projected = 0, 0
        for r in rows:
            genome, net = r["genome"], r["net"]
            if r["gid"] in chosen:
                if not self.budget.can_afford(self.steps):
                    raise RunFailure(3, f"generation {self.generation}: cannot afford "
                                        f"{self.steps} more steps ({self.budget.summary()})")
                self.budget.charge(self.steps)
                gen_steps += self.steps
                if self.max_conns is None or r["conns"] <= self.max_conns:
                    self.eligible_steps += self.steps
                lo, hi = param_bounds(net, gc)
                try:
                    theta_used, info = refine(net, self.X, self.y, self.steps, self.lr, lo, hi)
                except FloatingPointError as e:
                    raise RunFailure(7, f"genome {r['gid']}: {e}") from e
                projected += info["projected_steps"]
                steps = self.steps
            else:
                theta_used, steps = r["theta_pre"], 0
            net.set_params(theta_used)
            acc_post = net.accuracy(self.X, self.y)
            loss_post = loss(net, theta_used, self.X, self.y)
            written, shuffle, acc_inh = theta_used, None, None
            if self.strategy == "shuffled":
                if steps:
                    written, shuffle, acc_inh = shuffled_inheritance(
                        net, genome, (self.run_seed, self.generation, r["gid"]), self.X, self.y)
            else:
                apply_inheritance(self.strategy, net, genome)
            post_hash = check_inheritance(self.strategy, genome, config, r["hash_pre"],
                                          r["theta_pre"], written)
            penalty = self.lam * r["conns"]
            genome.fitness = acc_post - penalty
            snap = EvalSnapshot(
                generation=self.generation, genome_id=r["gid"], genotype=r["genotype"],
                theta_pre=_frozen(r["theta_pre"]), theta_used=_frozen(theta_used),
                steps=steps, fit_loss_pre=r["loss_pre"], fit_acc_pre=r["acc_pre"],
                fit_loss_post=loss_post, fit_acc_post=acc_post, fitness=genome.fitness,
                penalty=penalty, lam=self.lam, conns=r["conns"],
                nodes=complexity(genome)[0], genotype_hash=r["hash_pre"],
                theta_hash=theta_hash(theta_used))
            self._keep(snap)
            self.logged_steps += steps
            if self.log_fh is not None:
                line = {
                    "generation": self.generation, "genome_id": r["gid"],
                    "refined": steps > 0, "steps": steps,
                    "genotype_hash_pre": r["hash_pre"],
                    "genotype_hash_post": genome_hash(genome),
                    "theta_pre": theta_hash(r["theta_pre"]), "theta_used": snap.theta_hash,
                    "theta_post": post_hash, "conns": r["conns"], "nodes": snap.nodes,
                    "output_activation": genome.nodes[gc.output_keys[0]].activation,
                    "fit_acc_pre": r["acc_pre"], "fit_acc_post": acc_post,
                    "fit_loss_pre": r["loss_pre"], "fit_loss_post": loss_post,
                    "penalty": penalty, "fitness": genome.fitness}
                if self.strategy == "shuffled":          # absent from lamarck / baldwin logs
                    line.update(theta_inherited=theta_hash(written), shuffle=shuffle,
                                theta_used_values=theta_used.tolist() if steps else None,
                                fit_acc_inherited=acc_inh)
                self.log_fh.write(json.dumps(line) + "\n")

        fits = [g.fitness for _, g in genomes]
        best = max(rows, key=lambda r: r["genome"].fitness)
        self.history.append({
            "generation": self.generation,
            "best_fitness": max(fits), "mean_fitness": statistics.mean(fits),
            "best_fit_acc": best["genome"].fitness + self.lam * best["conns"],
            "best_conns": best["conns"],
            "mean_conns": statistics.mean(r["conns"] for r in rows),
            "pop": len(rows), "refined": len(chosen), "steps": gen_steps,
            "cum_steps": self.budget.spent, "projected_steps": projected,
            "out_sigmoid": sum(r["genome"].nodes[gc.output_keys[0]].activation == "sigmoid"
                               for r in rows),
        })
        self.generation += 1

    def _keep(self, snap: EvalSnapshot) -> None:
        if self.keep_all:
            self.snapshots.append(snap)
        key = (snap.genotype_hash, snap.theta_hash)
        if any((s.genotype_hash, s.theta_hash) == key for s in self.hall):
            return                       # identical phenotype already kept (earlier)
        self.hall.append(snap)
        self.hall.sort(key=lambda s: (-s.fitness, s.generation, s.genome_id))
        del self.hall[self.hall_size:]


def select_champion(hall, config, X_val, y_val, max_conns=None):
    """Best validation accuracy among hall snapshots that satisfy the cap.
    Ties: fewer connections, then the earlier snapshot."""
    scored = []
    for s in hall:
        if max_conns is not None and s.conns > max_conns:
            continue
        net = GenomeNetwork(s.genotype, config)
        net.set_params(s.theta_used)
        scored.append((net.accuracy(X_val, y_val), s))
    if not scored:
        raise RunFailure(5, f"no hall-of-fame snapshot with <= {max_conns} connections")
    best = max(scored, key=lambda t: (t[0], -t[1].conns, -t[1].generation, -t[1].genome_id))
    return best[1], best[0], scored


def run_meta() -> dict:
    """What is needed to reproduce this run: code version and environment."""
    def git(*a):
        r = subprocess.run(["git", *a], cwd=HERE, capture_output=True, text=True)
        return r.stdout.strip() if r.returncode == 0 else None
    return {
        "command": [sys.executable, *sys.argv],
        "git_commit": git("rev-parse", "HEAD"),
        "git_dirty": (git("status", "--porcelain") or "").splitlines(),
        "python": sys.version, "platform": platform.platform(),
        "cpu_count": os.cpu_count(),
        "packages": sorted(f"{d.metadata['Name']}=={d.version}"
                           for d in metadata.distributions()),
    }


def parse_args(argv=None):
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dataset", choices=DATASETS, default="spiral")
    ap.add_argument("--inherit", choices=("none", "lamarck", "baldwin", "shuffled"), required=True)
    ap.add_argument("--steps", type=int, default=10,
                    help="gradient steps per refined genome")
    ap.add_argument("--refine-fraction", type=float, default=1.0,
                    help="share of the population you refine (1.0 = all)")
    ap.add_argument("--budget", type=int, default=DEFAULT_BUDGET)
    ap.add_argument("--generations", type=int, default=None,
                    help="override the derived generation count (required with --steps 0)")
    ap.add_argument("--lam", type=float, default=0.0,
                    help="complexity penalty per enabled connection")
    ap.add_argument("--lr", type=float, default=0.05, help="Adam learning rate")
    ap.add_argument("--max-conns", type=int, default=None,
                    help="cap on enabled connections, enforced during reproduction")
    ap.add_argument("--hall-size", type=int, default=10)
    ap.add_argument("--speciation", choices=("adaptive", "static"), default="adaptive",
                    help="static = neat-python's fixed compatibility threshold")
    ap.add_argument("--species-band", type=int, nargs=2, default=(4, 12),
                    metavar=("MIN", "MAX"), help="adaptive target species count")
    ap.add_argument("--threshold-step", type=float, default=1.2)
    ap.add_argument("--threshold-bounds", type=float, nargs=2, default=(0.5, 100.0),
                    metavar=("MIN", "MAX"))
    ap.add_argument("--config", default=str(HERE / "neat_config.ini"))
    ap.add_argument("--run-id", default=None)
    ap.add_argument("--runs-dir", default=str(HERE / "runs"))
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args(argv)
    if (args.steps == 0) != (args.inherit == "none"):
        ap.error("--steps 0 goes with --inherit none, and only with it")
    if args.steps == 0 and args.generations is None:
        ap.error("--steps 0 needs an explicit --generations (plan() divides by "
                 "the steps per generation)")
    if args.steps < 0 or not 0 < args.refine_fraction <= 1:
        ap.error("--steps must be >= 0 and --refine-fraction in (0, 1]")
    return args


def main(argv=None) -> int:
    args = parse_args(argv)
    run_dir = Path(args.runs_dir) / (args.run_id or args.dataset)
    if run_dir.exists():
        print(f"{run_dir} exists — pick a new --run-id", file=sys.stderr)
        return 2

    config = make_config(args.config, args.max_conns)
    lo_n, hi_n = args.species_band
    if not 1 <= lo_n <= hi_n <= safe_limit(config):
        print(f"refused: species band {lo_n}-{hi_n} must lie within 1-{safe_limit(config)} "
              f"(pop_size // max(elitism, min_species_size))", file=sys.stderr)
        return 2
    configure(config, args.speciation, args.species_band, args.threshold_step,
              args.threshold_bounds, run_seed=args.seed)
    pop_size = config.pop_size
    quota = max(1, int(round(pop_size * args.refine_fraction))) if args.steps else 0
    generations = args.generations or plan(pop_size, args.steps,
                                           args.refine_fraction, args.budget)
    planned = quota * args.steps * generations
    if planned > args.budget:
        print(f"refused: {generations} generations x {quota} genomes x {args.steps} steps "
              f"= {planned:,} > budget {args.budget:,}", file=sys.stderr)
        return 2

    meta = run_meta()            # repository state before this run writes anything
    run_dir.mkdir(parents=True)
    shutil.copy(args.config, run_dir / "neat_config.ini")
    (run_dir / "args.json").write_text(json.dumps(
        {**vars(args), "pop_size": pop_size, "quota": quota,
         "generations_planned": generations, "steps_planned": planned}, indent=2))
    (run_dir / "run_meta.json").write_text(json.dumps(meta, indent=2))
    (run_dir / "split.json").write_text(json.dumps(split_info(args.dataset)))

    X_fit, y_fit, X_val, y_val = fit_val(args.dataset)
    budget = StepBudget(args.budget)
    print(f"dataset {args.dataset} | {args.inherit} | pop {pop_size} | {args.steps} "
          f"steps x {quota} genomes | -> {generations} generations, {planned:,} of "
          f"{args.budget:,} steps | lam {args.lam} | cap {args.max_conns}")

    with gzip.GzipFile(run_dir / "evaluations.jsonl.gz", "wb", mtime=0) as gz, \
            io.TextIOWrapper(gz, encoding="utf-8") as log_fh:
        evo = Evolution(config, X_fit, y_fit, strategy=args.inherit, steps=args.steps,
                        quota=quota, budget=budget, lam=args.lam, lr=args.lr,
                        max_conns=args.max_conns, hall_size=args.hall_size,
                        log_fh=log_fh, run_seed=args.seed)
        evo.planned = planned
        try:
            pop = neat.Population(config, seed=args.seed)
            if args.speciation == "adaptive":
                pop.add_reporter(SpeciesSafety(config, hi_n))
            if not args.quiet:
                pop.add_reporter(neat.StdOutReporter(False))
            pop.run(evo.evaluate, generations)
            champ, val_acc, scored = select_champion(evo.hall, config, X_val, y_val,
                                                     args.max_conns)
            if evo.eligible_steps != budget.spent:
                raise RunFailure(4, f"eligible steps {evo.eligible_steps} != spent {budget.spent}")
            per_gen = sum(h["steps"] for h in evo.history)
            if not budget.spent == planned == per_gen == evo.logged_steps:
                raise RunFailure(8, f"spent {budget.spent:,}, planned {planned:,}, per-generation "
                                    f"{per_gen:,}, logged {evo.logged_steps:,} — not all equal")
        except (RunFailure, SpeciationFailure) as e:
            _write_progress(run_dir, evo, budget, args)
            _write_failure(run_dir, e.code, str(e))
            print(f"RUN FAILED (exit {e.code}): {e}", file=sys.stderr)
            return e.code
        except BaseException as e:
            _write_progress(run_dir, evo, budget, args)
            _write_failure(run_dir, 1, f"{type(e).__name__}: {e}")
            raise

    _write_progress(run_dir, evo, budget, args)
    with (run_dir / "hall_of_fame.csv").open("w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["generation", "genome_id", "fitness", "fit_acc", "val_acc", "conns",
                    "nodes", "steps", "genotype_hash", "theta_hash"])
        for acc, s in scored:
            w.writerow([s.generation, s.genome_id, s.fitness, s.fit_acc_post, acc,
                        s.conns, s.nodes, s.steps, s.genotype_hash, s.theta_hash])
    write_champion(run_dir, champ, config, {
        "status": "ok", "dataset": args.dataset, "strategy": args.inherit,
        "seed": args.seed, "lam": args.lam, "max_conns": args.max_conns,
        "selection_rule": "max validation accuracy over hall of fame; ties: fewer "
                          "connections, then earlier snapshot",
        "champion": {"generation": champ.generation, "genome_id": champ.genome_id,
                     "fitness": champ.fitness, "penalty": champ.penalty,
                     "fit_acc": champ.fit_acc_post, "val_acc": val_acc,
                     "fit_loss": champ.fit_loss_post, "conns": champ.conns,
                     "nodes": champ.nodes, "steps": champ.steps},
        "budget": budget.summary(),
    })
    print(f"\ndataset          : {args.dataset}")
    print(f"generations      : {len(evo.history)}")
    print(f"budget           : {budget.summary()}")
    print(f"fit accuracy     : {champ.fit_acc_post:.3f}")
    print(f"val accuracy     : {val_acc:.3f}")
    print(f"champion size    : {champ.nodes} nodes, {champ.conns} enabled connections "
          f"(gen {champ.generation}, genome {champ.genome_id})")
    print(f"wrote {run_dir}/")
    return 0


def _write_progress(run_dir, evo, budget, args) -> None:
    if evo.history:
        with (run_dir / "fitness_history.csv").open("w", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=list(evo.history[0]))
            w.writeheader()
            w.writerows(evo.history)
    species = LoggedSpeciesSet.current
    if species is not None and species.rows:
        with (run_dir / "speciation.csv").open("w", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=list(species.rows[0]))
            w.writeheader()
            w.writerows(species.rows)
    (run_dir / "budget.json").write_text(json.dumps({
        "summary": budget.summary(), "spent": budget.spent, "limit": budget.limit,
        "refinements": budget.refinements, "planned": getattr(evo, "planned", None),
        "eligible_steps": evo.eligible_steps, "logged_steps": evo.logged_steps,
        "per_generation": [h["steps"] for h in evo.history],
        "cap_repairs": CappedGenome.repairs if args.max_conns is not None else None,
    }, indent=2))


def _write_failure(run_dir, code, reason) -> None:
    (run_dir / "failure.json").write_text(json.dumps(
        {"status": "failed", "exit_code": code, "reason": reason,
         "traceback": traceback.format_exc()}, indent=2))


if __name__ == "__main__":
    raise SystemExit(main())
