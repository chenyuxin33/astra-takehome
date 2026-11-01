"""Audit one Q1 run against the acceptance checks (CLAUDE.md §8).

    python audit_run.py final_s3 [final_s4 ...]

Reads only the run's own artifacts, with its own parsing (not evolve.py's
helpers), and exits non-zero if any check fails. Read-only: it plays no
episodes and writes nothing.
"""

from __future__ import annotations

import csv
import hashlib
import json
import pickle
import sys
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
BUDGET = 100_000_000
VALIDATION = range(500_000_000, 1_000_000_000)
HELD_OUT_FIRST = 1_000_000_000
SHAPED = {"best_fitness", "mean_fitness"}
RAW = {"best_score", "mean_score", "score_of_best"}


def audit(run_id: str) -> list[tuple[str, bool, str]]:
    d = HERE / "runs" / run_id
    out: list[tuple[str, bool, str]] = []

    def check(name, ok, detail=""):
        out.append((name, bool(ok), detail))
        return bool(ok)

    def load(name):
        p = d / name
        return json.loads(p.read_text()) if p.exists() else None

    sel, args, meta = load("selection.json"), load("args.json"), load("run_meta.json")
    log = (HERE / "runs" / f"{run_id}.log")
    log_text = log.read_text() if log.exists() else ""

    # Untracked files (the run's own outputs, new scripts) cannot change what
    # evolve.py ran; a modified tracked file can.
    dirty = (meta or {}).get("git_dirty") or []
    modified = [l for l in dirty if not l.startswith("??")]
    check("run_meta.json: commit recorded, no tracked file modified",
          meta and meta.get("git_commit") and not modified,
          f"{(meta or {}).get('git_commit', 'missing')[:10]}, modified {modified}, "
          f"{len(dirty) - len(modified)} untracked")
    if meta and meta.get("git_commit"):
        import subprocess
        code = ["evolve.py", "episode.py", "budget.py", "slimevolley.py"]
        same = all(subprocess.run(
            ["git", "diff", "--quiet", meta["git_commit"], "--", f], cwd=HERE).returncode == 0
            for f in code)
        cfg_same = (d / "neat_config.ini").read_bytes() == subprocess.run(
            ["git", "show", f"{meta['git_commit']}:q1_slimevolley/neat_config.ini"],
            cwd=HERE, capture_output=True).stdout
        check("code and config identical to the recorded commit",
              same and cfg_same, f"{', '.join(code)}, neat_config.ini")
    if not check("selection.json exists with status ok", sel and sel.get("status") == "ok",
                 (sel or {}).get("reason", "missing" if sel is None else "")):
        return out
    check("no fallback / failure text in the run log",
          log_text and "falling back" not in log_text and "SELECTION FAILED" not in log_text,
          f"{log.name}")

    # budget, re-summed from the log
    latest: dict[int, int] = defaultdict(int)
    for line in (d / "budget_log.jsonl").read_text().splitlines():
        if line.strip():
            r = json.loads(line)
            latest[r["pid"]] = max(latest[r["pid"]], r["cum_steps"])
    cap = BUDGET // args["workers"]
    total = sum(latest.values())
    check("total environment steps <= 100,000,000", total <= BUDGET, f"{total:,}")
    check("every worker within its per-process cap", max(latest.values()) <= cap,
          f"max {max(latest.values()):,} / {cap:,} over {len(latest)} workers")
    gen_lines = [l for l in log_text.splitlines()
                 if l.strip().startswith("[budget]") and "steps, busiest worker" in l]
    evo_total = int(gen_lines[-1].split("]")[1].split("/")[0].replace(",", ""))
    sel_steps = round(sum(c["select_steps"] * len(c["scores"]) for c in sel["candidates"]))
    check("selection steps charged to the budget", total - evo_total == sel_steps,
          f"log grew {total - evo_total:,} after evolution, selection played {sel_steps:,}")

    # hall of fame and champion identity
    with (d / "hall_of_fame.csv").open() as fh:
        keys = [r["genome"] for r in csv.DictReader(fh)]
    check("hall_of_fame.csv: distinct candidates, as many as selection scored",
          len(keys) == len(set(keys)) == len(sel["candidates"]) == args["select_top"],
          f"{len(keys)} candidates")
    blob = (d / "champion.pkl").read_bytes()
    best = max(sel["candidates"], key=lambda c: c["select_score"])
    check("champion.pkl sha256 = selection.json champion_sha256",
          hashlib.sha256(blob).hexdigest() == sel["champion_sha256"],
          sel["champion_sha256"][:12])
    check("champion genome = top fresh-seed selection score",
          pickle.loads(blob).key == sel["winner"]["genome"] == best["genome"],
          f"genome {best['genome']}, selection score {best['select_score']:+.3f}")

    # seeds actually used
    train = {s for gen in json.loads((d / "train_seeds.json").read_text()) for s in gen}
    select = set(sel["seeds"])
    val = load("eval_validation.json")
    val_seeds = {e["seed"] for e in val["episodes"]} if val else set()
    check("train / selection / validation seeds pairwise disjoint",
          not (train & select) and not (train & val_seeds) and not (select & val_seeds),
          f"{len(train)} train, {len(select)} selection, {len(val_seeds)} validation")
    check("no seed from the held-out range used anywhere",
          max(train | select | val_seeds) < HELD_OUT_FIRST)

    # metrics
    with (d / "fitness_history.csv").open() as fh:
        cols = set(csv.DictReader(fh).fieldnames)
    check("fitness_history has shaped and raw columns", SHAPED <= cols and RAW <= cols)
    if check("validation eval: 200 raw-score episodes on validation seeds",
             val and val["split"] == "validation" and val["n"] == 200
             and all(s in VALIDATION for s in val_seeds) and len(val_seeds) == 200,
             f"mean {val['mean']:+.3f}" if val else "missing"):
        check("validation json mean equals mean of its per-episode scores",
              abs(sum(e["score"] for e in val["episodes"]) / 200 - val["mean"]) < 1e-12)
    return out


def main(argv: list[str]) -> int:
    if not argv:
        print(__doc__)
        return 2
    failed = 0
    for run_id in argv:
        print(f"audit {run_id}")
        for name, ok, detail in audit(run_id):
            print(f"  [{'PASS' if ok else 'FAIL'}] {name}" + (f" — {detail}" if detail else ""))
            failed += not ok
    print(f"{'ALL PASS' if not failed else f'{failed} FAILED'}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
