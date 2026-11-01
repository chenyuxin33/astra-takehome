"""Q1 human-review demo: a read-only walk through the invariants behind the result.

    python review_demo.py --run final_sN

Runs in a few minutes on a laptop. It never trains, mutates or re-selects
anything, never plays a held-out seed, and writes only to a new directory
review/<run>_<timestamp>/ (plus a temp dir for item 8, deleted afterwards).
Exits non-zero if any check fails or a required artifact is missing.

  1  network output -> action truth table, and fixed-action movement
  2  same policy + same seed twice -> identical per-episode output
  3  sequential hand-written evaluator vs production evaluate.py, same seeds
  4  train / selection / validation / held-out seed disjointness (no held-out play)
  5  audit_run.py: selection.json, hall of fame, champion identity, budgets
  6  champion GIF + frame sheet, behaviour table (raw and shaped kept apart)
  7  champion vs random vs hand-written heuristic on the same diagnostic seeds
  8  the fixed selection failure: old stop rule now fails loudly, and a
     tampered champion is detected
"""

from __future__ import annotations

import argparse
import hashlib
import json
import pickle
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import numpy as np
from PIL import Image

import slimevolley as sv
from analyze import episode_stats
from audit_run import audit
from episode import THRESHOLD, action_from_outputs, run_episode
from evaluate import (HELD_OUT_BASE, VALIDATION_BASE, config_for, evaluate,
                      load_config, load_genome)
from evolve import SELECTION_BASE, SEEDS_PER_RUN, make_net
from heuristic import Tracker
from replay import record

HERE = Path(__file__).resolve().parent
DIAG = [VALIDATION_BASE + i for i in range(8)]          # items 2, 3, 6
COMPARE = [VALIDATION_BASE + i for i in range(20)]      # item 7
HELD_OUT = range(HELD_OUT_BASE, HELD_OUT_BASE + 100)    # item 4: compared, never played

checks: list[tuple[str, str, bool, str]] = []
summary: list[str] = []


def check(item: str, name: str, ok: bool, detail: str = "") -> bool:
    checks.append((item, name, bool(ok), detail))
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}" + (f" — {detail}" if detail else ""))
    return bool(ok)


def section(title: str) -> None:
    print(f"\n{title}")
    summary.append(f"\n## {title}\n")


class RandomNet:
    def __init__(self, seed):
        self.rng = np.random.default_rng(seed)

    def activate(self, obs):
        return self.rng.random(3)


def sequential_score(genome, config, seed) -> tuple[float, int]:
    """Hand-written evaluator, deliberately not episode.run_episode."""
    net = make_net(genome, config)
    env = sv.SlimeVolleyEnv()
    env.seed(seed)
    env.policy.reset()
    obs, total, steps, done = env.reset(), 0.0, 0, False
    while not done:
        act = [1 if o > 0.5 else 0 for o in net.activate(obs)]
        obs, r, done, _ = env.step(act)
        total, steps = total + r, steps + 1
    return total, steps


def item1() -> None:
    section("1. Output -> action mapping")
    rows = ["| outputs (fwd, back, jump) | action sent to env |", "|---|---|"]
    ok = True
    for bits in range(8):
        outs = [0.9 if bits >> k & 1 else 0.1 for k in range(3)]
        act = action_from_outputs(outs)
        ok &= act == [bits >> k & 1 for k in range(3)]
        rows.append(f"| {outs} | {act} |")
    edge = action_from_outputs([THRESHOLD, THRESHOLD + 1e-9, 0.0])
    print("\n".join(rows))
    summary.extend(rows)
    check("1", "truth table: output > 0.5 presses the button", ok)
    check("1", "boundary: exactly 0.5 does not press", edge == [0, 1, 0], str(edge))
    moves = {}
    for name, act in [("forward", [1, 0, 0]), ("backward", [0, 1, 0]),
                      ("jump", [0, 0, 1]), ("none", [0, 0, 0])]:
        env = sv.SlimeVolleyEnv()
        env.seed(DIAG[0])
        env.reset()
        a = env.game.agent_right
        x0, ymax = a.x, a.y
        for _ in range(10):
            env.step(act)
            ymax = max(ymax, a.y)
        moves[name] = (x0, a.x, ymax)
        line = f"{name:9s} x {x0:+6.2f} -> {a.x:+6.2f}, max height {ymax:.2f}"
        print(f"    {line}")
        summary.append(f"- `{line}`")
    check("1", "forward moves toward the net (x decreases)", moves["forward"][1] < moves["forward"][0])
    check("1", "backward moves away from the net", moves["backward"][1] > moves["backward"][0])
    check("1", "jump leaves the ground, none stays put",
          moves["jump"][2] > 1.5 + 1 and moves["none"][1] == moves["none"][0])


def item2(genome, config) -> None:
    section("2. Determinism")
    a, b = [], []
    for s in DIAG[:3]:
        for out in (a, b):
            env = sv.SlimeVolleyEnv()
            env.seed(s)
            out.append((run_episode(make_net(genome, config), env),
                        episode_stats(make_net(genome, config), s)))
    same = a == b
    for s, (ep, st) in zip(DIAG[:3], a):
        line = (f"seed {s}: score {ep['score']:+.0f}, steps {ep['steps']}, "
                f"returns {ep['returns']}, touches {st['touches']}")
        print(f"    {line} (x2)")
        summary.append(f"- `{line}`, identical on the second run: {same}")
    check("2", "same champion + same seed twice -> identical outputs", same)


def item3(run_dir, genome, config) -> None:
    section("3. Sequential evaluator vs production evaluate.py")
    prod = evaluate(run_dir / "champion.pkl", n=len(DIAG), split="validation")
    prod_by_seed = {e["seed"]: (e["score"], e["steps"]) for e in prod["episodes"]}
    seq = {s: sequential_score(genome, config, s) for s in DIAG}
    rows = ["| seed | sequential (score, steps) | evaluate.py (score, steps) |", "|---|---|---|"]
    rows += [f"| {s} | {seq[s]} | {prod_by_seed.get(s)} |" for s in DIAG]
    print("\n".join(rows))
    summary.extend(rows)
    check("3", "per-seed equality on 8 validation seeds",
          set(prod_by_seed) == set(DIAG) and all(seq[s] == prod_by_seed[s] for s in DIAG))


def item4(run_dir) -> None:
    section("4. Seed disjointness (held-out compared, never played)")
    train = {s for g in json.loads((run_dir / "train_seeds.json").read_text()) for s in g}
    sel = set(json.loads((run_dir / "selection.json").read_text())["seeds"])
    val = {e["seed"] for e in json.loads((run_dir / "eval_validation.json").read_text())["episodes"]}
    demo = set(DIAG) | set(COMPARE)
    held = set(HELD_OUT)
    sets = {"train": train, "selection": sel, "validation": val, "demo": demo, "held-out": held}
    for k, v in sets.items():
        line = f"{k:10s} {len(v):6d} seeds, range [{min(v):,} .. {max(v):,}]"
        print(f"    {line}")
        summary.append(f"- `{line}`")
    check("4", "train/selection disjoint from validation and held-out",
          not ((train | sel) & (val | held)) and not (train & sel))
    check("4", "demo seeds are validation seeds, none held-out",
          demo <= set(range(VALIDATION_BASE, HELD_OUT_BASE)) and not demo & held)
    check("4", "validation and held-out disjoint", not val & held)


def item5(run_id) -> None:
    section("5. Selection and budget audit (audit_run.py)")
    for name, ok, detail in audit(run_id):
        check("5", name, ok, detail)
        summary.append(f"- {'PASS' if ok else 'FAIL'}: {name} {('— ' + detail) if detail else ''}")


def item6(out, genome, config) -> None:
    section("6. Champion replay and behaviour table")
    net = make_net(genome, config)
    gif = out / "champion.gif"
    score, steps = record(net, str(gif), seed=DIAG[0], max_steps=3000)
    env = sv.SlimeVolleyEnv()
    env.seed(DIAG[0])
    ep = run_episode(make_net(genome, config), env)
    check("6", "replay.py's episode = run_episode on the same seed",
          (score, steps) == (ep["score"], ep["steps"]), f"score {score:+.0f}, {steps} steps")
    im = Image.open(gif)
    picks = [int(im.n_frames * f) for f in (0.05, 0.2, 0.35, 0.5, 0.65, 0.8, 0.9, 0.99)]
    sheet = Image.new("RGB", (640, 800), "white")
    for k, i in enumerate(picks):
        im.seek(min(i, im.n_frames - 1))
        sheet.paste(im.convert("RGB").resize((320, 200)), ((k % 2) * 320, (k // 2) * 200))
    sheet.save(out / "champion_frames.png")
    rows = ["| seed | raw score | steps | returns | touches | longest possession "
            "|| shaped: mean dist | shaped: stall steps |", "|---|---|---|---|---|---||---|---|"]
    stats = []
    for s in DIAG:
        st = episode_stats(make_net(genome, config), s)
        env = sv.SlimeVolleyEnv()
        env.seed(s)
        sh = run_episode(make_net(genome, config), env)
        stats.append((st, sh))
        rows.append(f"| {s} | {st['score']:+d} | {st['steps']} | {st['returns']} | "
                    f"{st['touches']} | {st['longest_hold']} || {sh['dist']:.2f} | {sh['stall']} |")
    print("\n".join(rows))
    summary.extend(rows)
    summary.append(f"\nGIF: `{gif.name}` (seed {DIAG[0]}), frames: `champion_frames.png`")
    check("6", "behaviour stats agree with run_episode (score, steps, returns)",
          all((st["score"], st["steps"], st["returns"]) == (sh["score"], sh["steps"], sh["returns"])
              for st, sh in stats))
    check("6", "GIF and frame sheet written",
          gif.stat().st_size > 0 and (out / "champion_frames.png").exists())


def item7(genome, config) -> None:
    section("7. Sanity check: champion vs random vs heuristic (20 validation seeds)")
    summary.append("*Not a performance estimate: 20 seeds, and the champion was "
                   "selected using validation seeds.*\n")
    policies = {"random": lambda s: RandomNet(s),
                "heuristic (Tracker 0.05/0.7)": lambda s: Tracker(0.05, 0.7),
                "champion": lambda s: make_net(genome, config)}
    rows = ["| policy | mean raw score | mean steps | mean returns |", "|---|---|---|---|"]
    means = {}
    for name, f in policies.items():
        eps = []
        for s in COMPARE:
            env = sv.SlimeVolleyEnv()
            env.seed(s)
            eps.append(run_episode(f(s), env))
        means[name] = statistics.mean(e["score"] for e in eps)
        rows.append(f"| {name} | {means[name]:+.2f} | "
                    f"{statistics.mean(e['steps'] for e in eps):.0f} | "
                    f"{statistics.mean(e['returns'] for e in eps):.1f} |")
    print("\n".join(rows))
    summary.extend(rows)
    check("7", "ordering random < heuristic < champion on these seeds",
          means["random"] < means["heuristic (Tracker 0.05/0.7)"] < means["champion"],
          ", ".join(f"{k} {v:+.2f}" for k, v in means.items()))


def item8(run_dir) -> None:
    section("8. Selection failure mode, and tamper detection")
    tmp = Path(tempfile.mkdtemp(prefix="q1_review_"))
    try:
        for f in ("evolve.py", "episode.py", "budget.py", "slimevolley.py", "neat_config.ini"):
            shutil.copy(HERE / f, tmp / f)
        cmd = [sys.executable, "evolve.py", "--run-id", "old_stop", "--budget", "1500000",
               "--workers", "3", "--episodes", "2", "--seed", "7", "--headroom-factor", "0"]
        print(f"    $ (temp copy) {' '.join(cmd[1:])}")
        summary.append(f"- old total-only stop simulated: `{' '.join(cmd[1:])}`")
        p = subprocess.run(cmd, cwd=tmp, capture_output=True, text=True)
        rd = tmp / "runs" / "old_stop"
        sel = json.loads((rd / "selection.json").read_text()) if (rd / "selection.json").exists() else {}
        check("8", "old stop rule -> exit 3, status failed, no champion.pkl",
              p.returncode == 3 and sel.get("status") == "failed"
              and not (rd / "champion.pkl").exists(),
              f"exit {p.returncode}: {sel.get('reason', '')[:90]}")
        check("8", "no fallback wording anywhere", "falling back" not in p.stdout + p.stderr)
        bad = bytearray((run_dir / "champion.pkl").read_bytes())
        bad[len(bad) // 2] ^= 0xFF
        want = json.loads((run_dir / "selection.json").read_text())["champion_sha256"]
        check("8", "a one-byte-tampered champion fails the sha256 check",
              hashlib.sha256(bytes(bad)).hexdigest() != want)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--run", required=True, help="run id under runs/, e.g. final_s3")
    args = ap.parse_args()
    run_dir = HERE / "runs" / args.run
    need = ["champion.pkl", "selection.json", "hall_of_fame.csv", "train_seeds.json",
            "eval_validation.json", "neat_config.ini", "args.json", "run_meta.json"]
    missing = [n for n in need if not (run_dir / n).exists()]
    if missing:
        print(f"missing required artifacts in {run_dir}: {missing}", file=sys.stderr)
        return 1

    out = HERE / "review" / f"{args.run}_{time.strftime('%Y%m%d_%H%M%S')}"
    out.mkdir(parents=True)
    t0 = time.time()
    commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=HERE,
                            capture_output=True, text=True).stdout.strip()
    blob = (run_dir / "champion.pkl").read_bytes()
    run_args = json.loads((run_dir / "args.json").read_text())
    header = [
        f"# Q1 review demo — {args.run}",
        "",
        f"- command: `python review_demo.py --run {args.run}`",
        f"- git commit (now): `{commit}`; run trained at "
        f"`{json.loads((run_dir / 'run_meta.json').read_text())['git_commit'][:10]}`",
        f"- champion: `runs/{args.run}/champion.pkl`, sha256 `{hashlib.sha256(blob).hexdigest()}`",
        f"- config: `runs/{args.run}/neat_config.ini`, recipe: episodes {run_args['episodes']}, "
        f"w_track {run_args['w_track']}, w_returns {run_args['w_returns']}, "
        f"w_stall {run_args['w_stall']}, seed {run_args['seed']}",
        f"- diagnostic seeds: {DIAG[0]}..{DIAG[-1]} (items 2, 3, 6), "
        f"{COMPARE[0]}..{COMPARE[-1]} (item 7) — all from the validation range",
        f"- held-out seeds {HELD_OUT.start}..{HELD_OUT.stop - 1}: compared in item 4, never played",
    ]
    print("\n".join(header))
    summary.extend(header)

    genome = load_genome(run_dir / "champion.pkl")
    config = load_config(config_for(run_dir / "champion.pkl"))
    item1()
    item2(genome, config)
    item3(run_dir, genome, config)
    item4(run_dir)
    item5(args.run)
    item6(out, genome, config)
    item7(genome, config)
    item8(run_dir)

    failed = [c for c in checks if not c[2]]
    summary.append("\n## Result\n")
    summary.append(f"{len(checks) - len(failed)}/{len(checks)} checks passed "
                   f"in {time.time() - t0:.0f} s.")
    summary.extend(f"- FAILED: item {c[0]}: {c[1]} {c[3]}" for c in failed)
    summary.append("""
## What this demo does not prove

- It does not estimate performance: items 3, 6 and 7 use 8-20 validation seeds,
  and the champion was chosen on validation. The reported number is the
  separate 100-episode held-out evaluation.
- It checks that evaluation, replay and selection agree with each other and
  with an independent re-implementation on a few seeds; it does not prove the
  environment's physics or the built-in opponent are what the assignment
  intended.
- Item 8 shows the *current* code fails loudly under the old stop rule; the
  full old-vs-new reproduction is `test_selection_budget.py` (case A).
- Behaviour descriptions in the report come from watching replays; this demo
  only checks the numbers behind them.
""")
    (out / "review_summary.md").write_text("\n".join(summary))
    print(f"\n{len(checks) - len(failed)}/{len(checks)} checks passed — {out}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
