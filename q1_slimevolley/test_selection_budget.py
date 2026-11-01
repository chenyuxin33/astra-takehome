"""Regression test for the champion-selection budget bug (fullJ / fullK).

    python test_selection_budget.py [--keep]

The bug: evolution stopped on the *total* step count, but budget.py also caps
each worker at budget // workers. Workers are unevenly loaded, so the busiest
one had too little headroom left for selection, hit its cap, and evolve.py
silently fell back to "highest training fitness" -- the winner's-curse rule
selection exists to replace.

Every case runs in a fresh temp copy of q1_slimevolley (nothing touches
runs/). Common arguments X: --budget 3M --workers 3 --episodes 2, default
selection (top 20 x 40 games), --seed 7.

  A  old evolve.py (commit OLD_COMMIT, which made fullJ/fullK), X plus
     --select-reserve 300000  ->  must reproduce the bug: exit 0, fallback
     message, champion.pkl written, no hall_of_fame.csv
  B  new evolve.py, X plus --headroom-factor 0 (old total-only stop)
     ->  must fail loudly: exit 3, selection.json "failed", no champion.pkl
  D  new evolve.py, X  ->  headroom >= per-worker cap, must refuse: exit 2,
     no run directory
  C  new evolve.py, X but --budget 9M  ->  must succeed, and is then checked
     independently of evolve.py's own code:
       - per-worker and total steps re-summed from budget_log.jsonl
       - selection steps are charged (log total grows by exactly the steps
         the selection episodes report)
       - champion.pkl sha256 / genome key match selection.json's winner
       - hall_of_fame.csv holds distinct candidates
       - the winner re-played sequentially with a fresh env and a
         hand-written loop reproduces its recorded per-seed scores

Exits non-zero if any check fails.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import pickle
import shutil
import subprocess
import sys
import tempfile
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
OLD_COMMIT = "083cae6"   # evolve.py as used by runs/fullJ and runs/fullK
FILES = ["evolve.py", "episode.py", "budget.py", "slimevolley.py", "neat_config.ini"]
X = ["--budget", "3000000", "--workers", "3", "--episodes", "2", "--seed", "7"]

results: list[tuple[str, bool, str]] = []


def check(name: str, ok: bool, detail: str = "") -> bool:
    results.append((name, ok, detail))
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}" + (f" — {detail}" if detail else ""))
    return ok


def make_copy(root: Path, label: str, commit: str | None) -> Path:
    d = root / label
    d.mkdir()
    for f in FILES:
        if commit is None:
            shutil.copy(HERE / f, d / f)
        else:
            src = subprocess.run(["git", "show", f"{commit}:q1_slimevolley/{f}"],
                                 cwd=REPO, capture_output=True, text=True, check=True)
            (d / f).write_text(src.stdout)
    return d


def run(d: Path, run_id: str, args: list[str]) -> subprocess.CompletedProcess:
    cmd = [sys.executable, "evolve.py", "--run-id", run_id, *args]
    print(f"  $ (cd {d.name}) {' '.join(cmd[1:])}")
    return subprocess.run(cmd, cwd=d, capture_output=True, text=True)


def worker_steps(log: Path) -> dict[int, int]:
    """Independent re-sum of budget_log.jsonl: latest cum_steps per pid."""
    latest: dict[int, int] = defaultdict(int)
    for line in log.read_text().splitlines():
        if line.strip():
            rec = json.loads(line)
            latest[rec["pid"]] = max(latest[rec["pid"]], rec["cum_steps"])
    return latest


def replay_scores(d: Path, genome_path: Path, seeds: list[int]) -> list[float]:
    """Sequential re-play in a subprocess with a hand-written loop.

    Deliberately not episode.run_episode: same rules (threshold 0.5, fresh
    env per seed, opponent RNN reset), written out again here.
    """
    code = f"""
import pickle, json, neat, slimevolley as sv
cfg = neat.Config(neat.DefaultGenome, neat.DefaultReproduction,
                  neat.DefaultSpeciesSet, neat.DefaultStagnation, "neat_config.ini")
g = pickle.load(open({str(genome_path)!r}, "rb"))
out = []
for seed in {seeds!r}:
    net = neat.nn.FeedForwardNetwork.create(g, cfg)
    env = sv.SlimeVolleyEnv(); env.seed(seed); env.policy.reset()
    obs, total, done = env.reset(), 0.0, False
    while not done:
        act = [1 if o > 0.5 else 0 for o in net.activate(obs)]
        obs, r, done, _ = env.step(act)
        total += r
    out.append(total)
print(json.dumps(out))
"""
    p = subprocess.run([sys.executable, "-c", code], cwd=d, capture_output=True,
                       text=True, check=True)
    return json.loads(p.stdout)


def case_a(root: Path) -> None:
    print(f"\nA: old evolve.py ({OLD_COMMIT}) reproduces the silent fallback")
    d = make_copy(root, "old", OLD_COMMIT)
    p = run(d, "A", [*X, "--select-reserve", "300000"])
    rd = d / "runs" / "A"
    check("A exit code 0 (the bug: failure looked like success)", p.returncode == 0,
          f"exit {p.returncode}")
    check("A printed the fallback warning", "falling back" in p.stdout,
          next((l.strip() for l in p.stdout.splitlines() if "falling back" in l), ""))
    check("A wrote champion.pkl anyway", (rd / "champion.pkl").exists())
    check("A wrote no hall_of_fame.csv", not (rd / "hall_of_fame.csv").exists())


def case_b(root: Path, d: Path) -> None:
    print("\nB: new evolve.py under the old total-only stop fails loudly")
    p = run(d, "B", [*X, "--headroom-factor", "0"])
    rd = d / "runs" / "B"
    sel = json.loads((rd / "selection.json").read_text()) if (
        rd / "selection.json").exists() else {}
    check("B exit code 3", p.returncode == 3, f"exit {p.returncode}")
    check("B selection.json status failed", sel.get("status") == "failed",
          sel.get("reason", "no selection.json"))
    check("B no champion.pkl", not (rd / "champion.pkl").exists())
    check("B no hall_of_fame.csv", not (rd / "hall_of_fame.csv").exists())
    check("B candidates kept for inspection", (rd / "hall_candidates.pkl").exists())
    check("B failure is on stderr", "SELECTION FAILED" in p.stderr)
    check("B no fallback wording", "falling back" not in p.stdout + p.stderr)


def case_d(root: Path, d: Path) -> None:
    print("\nD: new evolve.py refuses a budget that cannot fit selection")
    p = run(d, "D", X)
    check("D exit code 2", p.returncode == 2, p.stderr.strip()[:120])
    check("D created no run directory", not (d / "runs" / "D").exists())


def case_c(root: Path, d: Path) -> None:
    print("\nC: new evolve.py with enough budget succeeds, checked independently")
    args = [*X]
    args[args.index("--budget") + 1] = "9000000"
    p = run(d, "C", args)
    rd = d / "runs" / "C"
    if not check("C exit code 0", p.returncode == 0,
                 f"exit {p.returncode} {p.stderr.strip()[-200:]}"):
        return
    sel = json.loads((rd / "selection.json").read_text())
    plan = json.loads((rd / "args.json").read_text())["budget_plan"]
    cap, budget = plan["per_process_cap"], 9_000_000
    check("C selection.json status ok", sel["status"] == "ok")
    check("C no fallback wording", "falling back" not in p.stdout + p.stderr)

    steps = worker_steps(rd / "budget_log.jsonl")
    check("C every worker within its cap", max(steps.values()) <= cap,
          f"workers {sorted(steps.values())}, cap {cap:,}")
    check("C total within budget", sum(steps.values()) <= budget,
          f"{sum(steps.values()):,} / {budget:,}")
    # last per-generation line: "[budget] 3,460,541 / 7,144,000 steps, busiest ..."
    last = [l for l in p.stdout.splitlines() if l.strip().startswith("[budget]")
            and "steps, busiest worker" in l][-1]
    evo_total = int(last.split("]")[1].split("/")[0].replace(",", ""))
    sel_steps = round(sum(c["select_steps"] * len(c["scores"]) for c in sel["candidates"]))
    check("C selection steps charged to the budget",
          sum(steps.values()) - evo_total == sel_steps,
          f"log grew {sum(steps.values()) - evo_total:,}, selection played {sel_steps:,}")

    blob = (rd / "champion.pkl").read_bytes()
    check("C champion sha256 matches selection.json",
          hashlib.sha256(blob).hexdigest() == sel["champion_sha256"])
    champ = pickle.loads(blob)
    best = max(sel["candidates"], key=lambda c: c["select_score"])
    check("C champion is the top selection score",
          champ.key == sel["winner"]["genome"] == best["genome"],
          f"genome {champ.key}, score {best['select_score']:+.3f}")
    with (rd / "hall_of_fame.csv").open() as fh:
        keys = [r["genome"] for r in csv.DictReader(fh)]
    check("C hall_of_fame.csv candidates distinct",
          len(keys) == len(set(keys)) == len(sel["candidates"]) > 1,
          f"{len(keys)} candidates")

    replay = replay_scores(d, rd / "champion.pkl", sel["seeds"])
    check("C independent re-play reproduces per-seed scores",
          replay == best["scores"],
          f"{sum(replay) / len(replay):+.3f} over {len(replay)} seeds")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--keep", action="store_true", help="keep the temp directory")
    args = ap.parse_args()
    commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=REPO,
                            capture_output=True, text=True).stdout.strip()
    dirty = subprocess.run(["git", "status", "--porcelain", "q1_slimevolley"],
                           cwd=REPO, capture_output=True, text=True).stdout.strip()
    print(f"selection-budget regression test — HEAD {commit}"
          f"{' (working tree dirty)' if dirty else ''}, old code {OLD_COMMIT}")
    root = Path(tempfile.mkdtemp(prefix="q1_selection_test_"))
    try:
        new = make_copy(root, "new", None)
        case_a(root)
        case_b(root, new)
        case_d(root, new)
        case_c(root, new)
    finally:
        if args.keep:
            print(f"\nkept {root}")
        else:
            shutil.rmtree(root, ignore_errors=True)
    failed = [n for n, ok, _ in results if not ok]
    print(f"\n{len(results) - len(failed)}/{len(results)} checks passed")
    for n in failed:
        print(f"  FAILED: {n}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
