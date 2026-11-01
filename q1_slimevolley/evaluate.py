"""Score a saved genome on fresh, seeded episodes it never trained on.

    python evaluate.py runs/<run-id>/champion.pkl                 # 100 held-out
    python evaluate.py runs/<run-id>/champion.pkl --split validation

Seed ranges are disjoint by construction:
    training    [0, 500M)        evolve.py draws per-generation seeds here
    validation  [500M, 1B)       model selection: pilots, champion picking
    held-out    [1B, ...)        the reported number; looked at once per model

Evaluation steps are not charged to the training budget: this is measurement
of a finished run, not part of the run.
"""

from __future__ import annotations

import argparse
import json
import math
import multiprocessing as mp
import os
import pickle
import random
import statistics
from pathlib import Path

import neat

import slimevolley as sv
from episode import run_episode
from evolve import make_net

HERE = Path(__file__).parent
VALIDATION_BASE = 500_000_000
HELD_OUT_BASE = 1_000_000_000
SPLITS = {"validation": VALIDATION_BASE, "heldout": HELD_OUT_BASE}


def load_config(path):
    return neat.Config(neat.DefaultGenome, neat.DefaultReproduction,
                       neat.DefaultSpeciesSet, neat.DefaultStagnation, str(path))


def load_genome(path):
    with open(path, "rb") as fh:
        blob = pickle.load(fh)
    return blob["genome"] if isinstance(blob, dict) else blob


def config_for(genome_path: Path) -> Path:
    """The config a run was trained with (evolve.py copies it into the run dir)."""
    local = genome_path.parent / "neat_config.ini"
    return local if local.exists() else HERE / "neat_config.ini"


_W: dict = {}


def _init(genome_path: str, config_path: str) -> None:
    _W["net_args"] = (load_genome(genome_path), load_config(config_path))


def _one(seed: int) -> dict:
    env = sv.SlimeVolleyEnv()   # fresh env per episode: nothing carries over
    env.seed(seed)
    out = run_episode(make_net(*_W["net_args"]), env)
    out["seed"] = seed
    return out


def t_crit(df: int, z: float = 1.959964) -> float:
    """Two-sided 97.5% t quantile (Cornish-Fisher; < 0.001 off for df >= 10)."""
    return (z + (z**3 + z) / (4 * df)
            + (5 * z**5 + 16 * z**3 + 3 * z) / (96 * df**2))


def summarize(scores: list[float], boot: int = 10_000) -> dict:
    n, m = len(scores), statistics.mean(scores)
    sd = statistics.stdev(scores) if n > 1 else 0.0
    half = t_crit(n - 1) * sd / math.sqrt(n) if n > 1 else float("nan")
    rng = random.Random(0)
    means = sorted(statistics.mean(rng.choices(scores, k=n)) for _ in range(boot))
    return {"n": n, "mean": m, "sd": sd, "ci95": [m - half, m + half],
            "ci95_bootstrap": [means[int(0.025 * boot)], means[int(0.975 * boot)]]}


def evaluate(genome_path, n=100, split="heldout", config_path=None, workers=None):
    genome_path = Path(genome_path)
    config_path = Path(config_path) if config_path else config_for(genome_path)
    seeds = [SPLITS[split] + i for i in range(n)]
    ctx = mp.get_context("spawn")
    with ctx.Pool(workers or max(1, (os.cpu_count() or 2) - 1), initializer=_init,
                  initargs=(str(genome_path), str(config_path))) as pool:
        episodes = pool.map(_one, seeds)
    scores = [e["score"] for e in episodes]
    result = summarize(scores)
    result.update({
        "split": split, "genome": str(genome_path), "config": str(config_path),
        "wins": sum(s > 0 for s in scores), "draws": sum(s == 0 for s in scores),
        "losses": sum(s < 0 for s in scores),
        "mean_steps": statistics.mean(e["steps"] for e in episodes),
        "timeouts": sum(e["steps"] >= 3000 for e in episodes),
        "mean_returns": statistics.mean(e["returns"] for e in episodes),
        "episodes": episodes,
    })
    return result


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("genome")
    ap.add_argument("--episodes", type=int, default=100)
    ap.add_argument("--split", choices=SPLITS, default="heldout")
    ap.add_argument("--config", default=None)
    ap.add_argument("--workers", type=int, default=None)
    ap.add_argument("--out", default=None,
                    help="json path; default eval_<split>.json beside the genome")
    args = ap.parse_args()

    r = evaluate(args.genome, args.episodes, args.split, args.config, args.workers)
    out = Path(args.out) if args.out else (
        Path(args.genome).parent / f"eval_{args.split}.json")
    out.write_text(json.dumps(r, indent=1))
    lo, hi = r["ci95"]
    blo, bhi = r["ci95_bootstrap"]
    print(f"{args.split}: {r['n']} episodes  mean {r['mean']:+.3f}  sd {r['sd']:.3f}")
    print(f"  95% CI (t)         [{lo:+.3f}, {hi:+.3f}]")
    print(f"  95% CI (bootstrap) [{blo:+.3f}, {bhi:+.3f}]")
    print(f"  W/D/L {r['wins']}/{r['draws']}/{r['losses']}  mean steps "
          f"{r['mean_steps']:.0f}  timeouts {r['timeouts']}  "
          f"returns/episode {r['mean_returns']:.1f}")
    print(f"  -> {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
