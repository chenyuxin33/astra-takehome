"""Plot a run's fitness_history.csv.

    python plot_fitness.py runs/<run-id> [--heldout -1.23]

Top panel: fitness (what selection saw, shaping included). Bottom panel: the
raw game score behind it, which is the number comparable to the targets.
Writes runs/<run-id>/fitness_curve.png.
"""

from __future__ import annotations

import argparse
import csv
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402


def rolling(xs, k):
    out = []
    for i in range(len(xs)):
        w = xs[max(0, i - k + 1):i + 1]
        out.append(sum(w) / len(w))
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("run_dir")
    ap.add_argument("--heldout", type=float, default=None,
                    help="champion's held-out mean, drawn as a reference line")
    ap.add_argument("--smooth", type=int, default=10)
    args = ap.parse_args()

    run = Path(args.run_dir)
    with (run / "fitness_history.csv").open() as fh:
        rows = list(csv.DictReader(fh))
    g = [int(r["generation"]) for r in rows]
    col = {k: [float(r[k]) for r in rows] for k in rows[0] if k != "generation"}

    fig, (a1, a2) = plt.subplots(2, 1, figsize=(9, 7), sharex=True)
    for ax, best, mean, label in (
        (a1, "best_fitness", "mean_fitness", "fitness (incl. shaping)"),
        (a2, "best_score", "mean_score", "raw game score"),
    ):
        for key, colour, name in ((best, "#1f6fb2", "population best"),
                                  (mean, "#d9822b", "population mean")):
            ax.plot(g, col[key], color=colour, alpha=0.25, lw=0.8)
            ax.plot(g, rolling(col[key], args.smooth), color=colour, lw=1.8,
                    label=f"{name} ({args.smooth}-gen mean)")
        ax.set_ylabel(label)
        ax.grid(alpha=0.3)
    a2.axhline(-4.9, color="grey", ls=":", lw=1, label="random play (-4.9)")
    if args.heldout is not None:
        a2.axhline(args.heldout, color="#2a9d55", ls="--", lw=1.2,
                   label=f"champion, 100 held-out ({args.heldout:+.2f})")
    a2.set_xlabel("generation")
    a1.legend(loc="lower right", fontsize=8)
    a2.legend(loc="lower right", fontsize=8)
    a1.set_title(f"{run.name}: per-generation best and mean "
                 "(every genome plays the same seeds each generation)")
    fig.tight_layout()
    out = run / "fitness_curve.png"
    fig.savefig(out, dpi=130)
    print(f"-> {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
