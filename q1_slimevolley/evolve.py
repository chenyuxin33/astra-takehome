"""Evolve a slime-volleyball agent with NEAT.

Usage:
    python evolve.py --generations 50
    python evolve.py --budget 2000000 --generations 20 --workers 4
    python evolve.py --episodes 4 --w-track 0.2 --w-returns 0.1 --run-id shaped

Writes to runs/<run-id>/:
    fitness_history.csv   per generation: best/mean fitness, and the raw
                          game score behind it (fitness may include shaping)
    champion.pkl          the genome chosen by end-of-run re-evaluation
                          (only written if that selection succeeded)
    hall_of_fame.csv      the candidates re-evaluated, and how they scored
    selection.json        selection status (ok/failed), seeds, per-candidate
                          scores, winner, champion sha256; on failure also
                          hall_candidates.pkl, and the process exits non-zero
    neat_config.ini       copy of the config this run used
    args.json             the command-line arguments and budget plan
    run_meta.json         git commit + dirty files, command, python,
                          platform, installed package versions
    train_seeds.json      the seeds every generation actually played
    budget_log.jsonl      step accounting (see budget.py)

Fitness, per genome, is the mean over `--episodes` games of
    score + w_returns * returns + w_survival * steps / 3000 - w_track * dist
          - w_stall * stall / 100
where every genome in a generation plays the same seeds (common random
numbers), so genomes are ranked on identical serves rather than on luck.

Budget: budget.py caps each worker at budget // workers, and workers do not
share load evenly. Evolution therefore stops when the busiest worker comes
within H steps of its cap, where H covers champion selection plus one more
generation, each at --headroom-factor times a worker's fair share:
    H = factor * (top * select_eps * 3000 / workers
                  + pop * episodes * 3000 / workers)
Exit codes: 0 ok, 2 refused to start (H >= cap), 3 selection failed,
130 interrupted.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import csv
import json
import multiprocessing as mp
import os
import pickle
import platform
import subprocess
import shutil
import statistics
import sys
import traceback
from collections import defaultdict
from importlib import metadata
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
MAX_EPISODE_STEPS = 3000   # SlimeVolleyEnv.t_limit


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


def process_steps(log_path) -> dict[int, int]:
    """Latest cumulative step count per worker pid (as budget.total_steps)."""
    path = Path(log_path)
    latest: dict[int, int] = defaultdict(int)
    if path.exists():
        with path.open() as fh:
            for line in fh:
                try:
                    rec = json.loads(line)
                except json.JSONDecodeError:
                    continue
                latest[rec["pid"]] = max(latest[rec["pid"]], rec["cum_steps"])
    return dict(latest)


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

    def __init__(self, budget_log: Path, limit: int, worker_limit: int):
        self.budget_log = budget_log
        self.limit = limit
        self.worker_limit = worker_limit
        self.stop_reason = None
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
        busiest = max(process_steps(self.budget_log).values(), default=0)
        print(f"  [budget] {spent:,} / {self.limit:,} steps, busiest worker "
              f"{busiest:,} / {self.worker_limit:,}", flush=True)
        if spent >= self.limit or busiest >= self.worker_limit:
            self.stop_reason = (f"budget headroom reached: total {spent:,}, "
                                f"busiest worker {busiest:,}")
            print(f"  [budget] {self.stop_reason} — stopping", flush=True)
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
    ap.add_argument("--headroom-factor", type=float, default=2.0,
                    help="multiple of a worker's fair share of selection + one "
                         "generation kept free below its cap; 0 reproduces the "
                         "old total-only stop (regression testing only)")
    args = ap.parse_args()

    config = neat.Config(
        neat.DefaultGenome,
        neat.DefaultReproduction,
        neat.DefaultSpeciesSet,
        neat.DefaultStagnation,
        args.config,
    )
    per_process_cap = max(1, args.budget // max(1, args.workers))
    select_steps = args.select_top * args.select_episodes * MAX_EPISODE_STEPS
    gen_steps = config.pop_size * args.episodes * MAX_EPISODE_STEPS
    headroom = int(args.headroom_factor * (select_steps + gen_steps) / args.workers)
    if headroom >= per_process_cap:
        print(f"refusing to start: headroom {headroom:,} >= per-worker cap "
              f"{per_process_cap:,}; selection could not fit in the budget",
              file=sys.stderr)
        return 2

    run_dir = HERE / "runs" / args.run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    budget_log = run_dir / "budget_log.jsonl"
    if budget_log.exists():
        raise SystemExit(f"{budget_log} exists — pick a new --run-id")
    shutil.copy(args.config, run_dir / "neat_config.ini")
    (run_dir / "run_meta.json").write_text(json.dumps(run_meta(), indent=1))
    budget_plan = {"per_process_cap": per_process_cap, "headroom": headroom,
                   "worker_stop_at": per_process_cap - headroom,
                   "total_stop_at": args.budget - headroom * args.workers,
                   "selection_steps_max": select_steps,
                   "generation_steps_max": gen_steps}
    (run_dir / "args.json").write_text(
        json.dumps({**vars(args), "budget_plan": budget_plan}, indent=1))
    print(f"  [budget] plan: {budget_plan}", flush=True)

    pop = neat.Population(config, seed=args.seed)
    pop.add_reporter(neat.StdOutReporter(False))
    recorder = RunRecorder(budget_log, budget_plan["total_stop_at"],
                           budget_plan["worker_stop_at"])
    pop.add_reporter(recorder)

    stopped_early = False
    interrupted = False

    ctx = mp.get_context("spawn")
    pool = ctx.Pool(
        processes=args.workers,
        initializer=_init_worker,
        initargs=(str(run_dir), args.config, per_process_cap),
    )
    seed_base = args.seed * SEEDS_PER_RUN
    gen = [0]
    train_seeds: list[list[int]] = []  # per generation, including a cut-off one

    def evaluate(genomes, cfg):
        seeds = [seed_base + gen[0] * args.episodes + i for i in range(args.episodes)]
        train_seeds.append(seeds)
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
        # A worker hit its hard cap mid-generation: the headroom was too small.
        # Selection below will then fail on that worker and say so.
        recorder.stop_reason = f"worker hit its hard cap during evolution: {exc}"
        print(f"  [budget] {exc} — stopping", flush=True)
        stopped_early = True
    except KeyboardInterrupt:
        recorder.stop_reason = "interrupted"
        print("  interrupted — writing history, skipping selection", flush=True)
        stopped_early = interrupted = True

    with (run_dir / "fitness_history.csv").open("w", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(["generation", "best_fitness", "mean_fitness",
                         "score_of_best", "best_score", "mean_score", "mean_steps",
                         "mean_returns", "mean_dist", "mean_stall"])
        writer.writerows(recorder.history)

    (run_dir / "train_seeds.json").write_text(json.dumps(train_seeds))

    # Champion selection. A generation's best is the max over a noisy
    # population, so its fitness is biased upward; re-score the top
    # candidates on fresh seeds (same seeds for all) and keep the best mean.
    # These steps go through the budgeted env like any others. One task per
    # (candidate, seed) so the work spreads evenly over workers. There is no
    # fallback: if selection cannot finish, no champion is written.
    candidates, seen = [], set()
    for h in sorted(recorder.hall, key=lambda h: h[1], reverse=True):
        if h[2].key not in seen:  # elites recur across generations
            seen.add(h[2].key)
            candidates.append(h)
    candidates = candidates[:args.select_top]
    sel_seeds = [SELECTION_BASE + seed_base + i for i in range(args.select_episodes)]
    selection = {"status": "failed", "evolution_stop_reason": recorder.stop_reason,
                 "generations": len(recorder.history), "seeds": sel_seeds,
                 "budget_plan": budget_plan}
    rows, champion = [], None
    try:
        if interrupted:
            raise RuntimeError("run interrupted before selection")
        if not candidates:
            raise RuntimeError("hall of fame is empty")
        tasks = [(pickle.dumps(g), [s], 0.0, 0.0, 0.0, 0.0)
                 for _, _, g in candidates for s in sel_seeds]
        results = pool.map(_eval_one, tasks)
        per = len(sel_seeds)
        for i, (gen_, fit, g) in enumerate(candidates):
            eps = results[i * per:(i + 1) * per]
            rows.append({"generation": gen_, "genome": g.key, "train_fitness": fit,
                         "scores": [e["score"] for e in eps],
                         "select_score": statistics.mean(e["score"] for e in eps),
                         "select_steps": statistics.mean(e["steps"] for e in eps),
                         "select_returns": statistics.mean(e["returns"] for e in eps)})
        best = max(range(len(rows)), key=lambda i: rows[i]["select_score"])
        champion = candidates[best][2]
    except BaseException as exc:  # noqa: BLE001 — recorded, then exit non-zero
        selection["reason"] = f"{type(exc).__name__}: {exc}"
        selection["traceback"] = traceback.format_exc()
        champion = None
    finally:
        pool.close()
        pool.join()

    steps_by_worker = process_steps(budget_log)
    selection["steps_total"] = sum(steps_by_worker.values())
    selection["steps_by_worker"] = sorted(steps_by_worker.values())
    if champion is not None:
        over = [n for n in steps_by_worker.values() if n > per_process_cap]
        if over or selection["steps_total"] > args.budget:
            selection["reason"] = f"budget exceeded: workers {over}"
            champion = None

    if champion is None:
        with (run_dir / "hall_candidates.pkl").open("wb") as fh:
            pickle.dump(candidates, fh)
        (run_dir / "selection.json").write_text(json.dumps(selection, indent=1))
        print(f"\nSELECTION FAILED — no champion written: {selection['reason']}",
              file=sys.stderr, flush=True)
        print(f"  details: {run_dir / 'selection.json'}", file=sys.stderr)
        return 130 if interrupted else 3

    blob = pickle.dumps(champion)
    (run_dir / "champion.pkl").write_bytes(blob)
    rows.sort(key=lambda r: r["select_score"], reverse=True)
    with (run_dir / "hall_of_fame.csv").open("w", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(["generation", "genome", "train_fitness",
                         "select_score", "select_steps", "select_returns"])
        writer.writerows([(r["generation"], r["genome"], r["train_fitness"],
                           r["select_score"], r["select_steps"], r["select_returns"])
                          for r in rows])
    selection.update({"status": "ok", "candidates": rows,
                      "winner": {"genome": champion.key,
                                 "select_score": rows[0]["select_score"]},
                      "champion_sha256": hashlib.sha256(blob).hexdigest()})
    (run_dir / "selection.json").write_text(json.dumps(selection, indent=1))

    top = rows[0]
    print(f"\nwrote {run_dir}/")
    print(f"  generations completed: {len(recorder.history)}")
    print(f"  steps used:            {selection['steps_total']:,} "
          f"(busiest worker {max(steps_by_worker.values()):,} / {per_process_cap:,})")
    print(f"  champion: genome {top['genome']} from gen {top['generation']}, train "
          f"fitness {top['train_fitness']:.2f}, selection score "
          f"{top['select_score']:+.2f} over {args.select_episodes} games")
    if stopped_early:
        print("  (stopped before the requested generation count)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
