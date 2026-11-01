"""Evolve a slime-volleyball agent with NEAT.

Usage:
    python evolve.py --generations 50
    python evolve.py --budget 2000000 --generations 20 --workers 4
    python evolve.py --episodes 4 --w-track 0.2 --w-returns 0.1 --run-id shaped

Writes to runs/<run-id>/:
    fitness_history.csv   per generation: best/mean fitness, and the raw
                          game score behind it (fitness may include shaping)
    champion.pkl          the genome chosen by end-of-run re-evaluation
    hall_of_fame.csv      the candidates re-evaluated, and how they scored
    neat_config.ini       copy of the config this run used
    args.json             the command-line arguments
    budget_log.jsonl      step accounting (see budget.py)

Fitness, per genome, is the mean over `--episodes` games of
    score + w_returns * returns + w_survival * steps / 3000 - w_track * dist
          - w_stall * stall / 100
where every genome in a generation plays the same seeds (common random
numbers), so genomes are ranked on identical serves rather than on luck.
"""

from __future__ import annotations

import argparse
import copy
import csv
import json
import multiprocessing as mp
import os
import pickle
import shutil
import statistics
import sys
from pathlib import Path

import neat

sys.path.insert(0, str(Path(__file__).parent))

import slimevolley  # noqa: E402
from budget import BudgetExhausted, BudgetedEnv, StepBudget, total_steps  # noqa: E402
from episode import run_episode  # noqa: E402

HERE = Path(__file__).parent
_W: dict = {}

# Training seeds live in [0, 500M); evaluate.py's validation and held-out
# ranges start at 500M and 1B. Per-generation seeds come from the bottom of the
# range, end-of-run champion selection from SELECTION_BASE upward.
SEEDS_PER_RUN = 10_000_000
SELECTION_BASE = 400_000_000


def _init_worker(run_dir: str, config_path: str, per_process_cap: int) -> None:
    budget = StepBudget(Path(run_dir) / "budget_log.jsonl", per_process_cap)
    _W["budget"] = budget
    _W["env"] = BudgetedEnv(slimevolley.SlimeVolleyEnv(), budget)
    _W["config"] = neat.Config(
        neat.DefaultGenome,
        neat.DefaultReproduction,
        neat.DefaultSpeciesSet,
        neat.DefaultStagnation,
        config_path,
    )


def make_net(genome, config):
    """Build the network class that matches the config's `feed_forward` setting.

    Reusable — call this from your own evaluation and replay code so it stays in
    step with whatever you put in neat_config.ini.
    """
    if config.genome_config.feed_forward:
        return neat.nn.FeedForwardNetwork.create(genome, config)
    return neat.nn.RecurrentNetwork.create(genome, config)


def _eval_one(task: tuple) -> dict:
    """Play one genome on each seed; return mean fitness and raw stats."""
    genome_bytes, seeds, w_returns, w_survival, w_track, w_stall = task
    genome = pickle.loads(genome_bytes)
    net = make_net(genome, _W["config"])
    env = _W["env"]
    episodes = []
    try:
        for seed in seeds:
            env.seed(seed)
            episodes.append(run_episode(net, env))  # resets net + opponent
    except BudgetExhausted:
        _W["budget"].flush()
        raise
    _W["budget"].flush()
    fit = [e["score"] + w_returns * e["returns"] + w_survival * e["steps"] / 3000
           - w_track * e["dist"] - w_stall * e["stall"] / 100 for e in episodes]
    return {"fitness": statistics.mean(fit),
            "score": statistics.mean(e["score"] for e in episodes),
            "steps": statistics.mean(e["steps"] for e in episodes),
            "returns": statistics.mean(e["returns"] for e in episodes),
            "dist": statistics.mean(e["dist"] for e in episodes),
            "stall": statistics.mean(e["stall"] for e in episodes)}


class BudgetReached(Exception):
    """Signals the driver to stop evolving."""


class RunRecorder(neat.reporting.BaseReporter):
    """Records per-generation stats, keeps a hall of fame, stops at the budget."""

    def __init__(self, budget_log: Path, limit: int):
        self.budget_log = budget_log
        self.limit = limit
        self.history: list[tuple] = []
        self.hall: list[tuple[int, float, object]] = []  # (gen, fitness, genome)
        self.stats: dict[int, dict] = {}  # genome key -> latest _eval_one result
        self._gen = 0

    def post_evaluate(self, config, population, species, best_genome):
        genomes = [g for g in population.values() if g.fitness is not None]
        if genomes:
            fits = [g.fitness for g in genomes]
            scores = [self.stats[g.key]["score"] for g in genomes]
            steps = [self.stats[g.key]["steps"] for g in genomes]
            rets = [self.stats[g.key]["returns"] for g in genomes]
            dists = [self.stats[g.key]["dist"] for g in genomes]
            stalls = [self.stats[g.key]["stall"] for g in genomes]
            best = max(genomes, key=lambda g: g.fitness)
            self.history.append((
                self._gen, max(fits), statistics.mean(fits),
                self.stats[best.key]["score"], max(scores),
                statistics.mean(scores), statistics.mean(steps),
                statistics.mean(rets), statistics.mean(dists),
                statistics.mean(stalls)))
        if best_genome is not None and best_genome.fitness is not None:
            # Snapshot: genomes survive into later generations and are
            # re-evaluated in place, which would overwrite .fitness here.
            self.hall.append((self._gen, best_genome.fitness,
                              copy.deepcopy(best_genome)))
        self._gen += 1

        spent = total_steps(self.budget_log)
        print(f"  [budget] {spent:,} / {self.limit:,} steps", flush=True)
        if spent >= self.limit:
            print("  [budget] limit reached — stopping", flush=True)
            raise BudgetReached


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--generations", type=int, default=100_000,
                    help="upper bound; the step budget normally stops the run")
    ap.add_argument("--budget", type=int, default=100_000_000,
                    help="total environment steps across all workers")
    ap.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 2) - 1))
    ap.add_argument("--config", default=str(HERE / "neat_config.ini"))
    ap.add_argument("--run-id", default="run")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--episodes", type=int, default=1,
                    help="games per genome per generation (same seeds for all)")
    ap.add_argument("--w-returns", type=float, default=0.0,
                    help="fitness bonus per ball sent over the net")
    ap.add_argument("--w-survival", type=float, default=0.0,
                    help="fitness bonus for lasting the full 3000 steps")
    ap.add_argument("--w-track", type=float, default=0.0,
                    help="fitness penalty per unit of mean horizontal distance "
                         "to the ball while it is on our half")
    ap.add_argument("--w-stall", type=float, default=0.0,
                    help="fitness penalty per 100 steps the ball stays on our "
                         "half beyond episode.HOLD_LIMIT in a row")
    ap.add_argument("--select-top", type=int, default=20,
                    help="hall-of-fame candidates re-evaluated at the end")
    ap.add_argument("--select-episodes", type=int, default=40,
                    help="fresh games per candidate in that re-evaluation")
    ap.add_argument("--select-reserve", type=int, default=3_000_000,
                    help="steps held back from evolution for champion selection")
    args = ap.parse_args()

    run_dir = HERE / "runs" / args.run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    budget_log = run_dir / "budget_log.jsonl"
    if budget_log.exists():
        raise SystemExit(f"{budget_log} exists — pick a new --run-id")
    shutil.copy(args.config, run_dir / "neat_config.ini")
    (run_dir / "args.json").write_text(json.dumps(vars(args), indent=1))

    config = neat.Config(
        neat.DefaultGenome,
        neat.DefaultReproduction,
        neat.DefaultSpeciesSet,
        neat.DefaultStagnation,
        args.config,
    )
    pop = neat.Population(config, seed=args.seed)
    pop.add_reporter(neat.StdOutReporter(False))
    evolve_limit = args.budget - args.select_reserve
    recorder = RunRecorder(budget_log, evolve_limit)
    pop.add_reporter(recorder)

    per_process_cap = max(1, args.budget // max(1, args.workers))
    stopped_early = False

    ctx = mp.get_context("spawn")
    pool = ctx.Pool(
        processes=args.workers,
        initializer=_init_worker,
        initargs=(str(run_dir), args.config, per_process_cap),
    )
    seed_base = args.seed * SEEDS_PER_RUN
    gen = [0]

    def evaluate(genomes, cfg):
        seeds = [seed_base + gen[0] * args.episodes + i for i in range(args.episodes)]
        gen[0] += 1
        tasks = [(pickle.dumps(g), seeds, args.w_returns, args.w_survival,
                  args.w_track, args.w_stall) for _, g in genomes]
        for (_, genome), res in zip(genomes, pool.map(_eval_one, tasks)):
            genome.fitness = res["fitness"]
            recorder.stats[genome.key] = res

    try:
        pop.run(evaluate, args.generations)
    except BudgetReached:
        stopped_early = True
    except BudgetExhausted as exc:
        print(f"  [budget] {exc} — stopping", flush=True)
        stopped_early = True
    except KeyboardInterrupt:
        print("  interrupted — writing what we have", flush=True)
        stopped_early = True

    with (run_dir / "fitness_history.csv").open("w", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(["generation", "best_fitness", "mean_fitness",
                         "score_of_best", "best_score", "mean_score", "mean_steps",
                         "mean_returns", "mean_dist", "mean_stall"])
        writer.writerows(recorder.history)

    # Champion selection. A generation's best is the max over a noisy
    # population, so its fitness is biased upward; re-score the top
    # candidates on fresh seeds (same seeds for all) and keep the best mean.
    # These steps go through the budgeted env like any others.
    champion, rows = None, []
    candidates, seen = [], set()
    for h in sorted(recorder.hall, key=lambda h: h[1], reverse=True):
        if h[2].key not in seen:  # elites recur across generations
            seen.add(h[2].key)
            candidates.append(h)
    candidates = candidates[:args.select_top]
    if candidates:
        sel_seeds = [SELECTION_BASE + seed_base + i for i in range(args.select_episodes)]
        tasks = [(pickle.dumps(g), sel_seeds, 0.0, 0.0, 0.0, 0.0)
                 for _, _, g in candidates]
        try:
            results = pool.map(_eval_one, tasks)
            rows = [(gen_, g.key, fit, r["score"], r["steps"], r["returns"])
                    for (gen_, fit, g), r in zip(candidates, results)]
            best = max(range(len(rows)), key=lambda i: rows[i][3])
            champion = candidates[best][2]
        except BudgetExhausted as exc:
            print(f"  [budget] {exc} during selection — falling back to the "
                  "highest training fitness", flush=True)
            champion = candidates[0][2]
    pool.close()
    pool.join()

    if rows:
        with (run_dir / "hall_of_fame.csv").open("w", newline="") as fh:
            writer = csv.writer(fh)
            writer.writerow(["generation", "genome", "train_fitness",
                             "select_score", "select_steps", "select_returns"])
            writer.writerows(sorted(rows, key=lambda r: r[3], reverse=True))
    if champion is not None:
        with (run_dir / "champion.pkl").open("wb") as fh:
            pickle.dump(champion, fh)

    print(f"\nwrote {run_dir}/")
    print(f"  generations completed: {len(recorder.history)}")
    print(f"  steps used:            {total_steps(budget_log):,}")
    if rows:
        top = max(rows, key=lambda r: r[3])
        print(f"  champion: genome {top[1]} from gen {top[0]}, train fitness "
              f"{top[2]:.2f}, selection score {top[3]:+.2f} "
              f"over {args.select_episodes} games")
    if stopped_early:
        print("  (stopped before the requested generation count)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
