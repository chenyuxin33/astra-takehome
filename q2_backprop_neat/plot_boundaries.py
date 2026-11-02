"""Decision-boundary plots of the frozen Q2 champions (report section 7).

    python plot_boundaries.py      # writes figures/boundaries.png and figures/boundary_<dataset>_<kind>.png

Plots the six networks the Gate C manifest froze: per dataset, the headline
network (the A3 'unconstrained best single') and the best single network
with <= 6 enabled connections. Every network is loaded through
champion_io.load_champion, so the plotted network is the refined phenotype
the run selected, with every hash checked. The points drawn are the train
split (fit + validation); the held-out points are not drawn. Titles quote
the frozen held-out accuracy from heldout_report.json. Selects nothing.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from champion_io import load_champion, run_config  # noqa: E402
from network import GenomeNetwork, complexity  # noqa: E402
from splits import fit_val  # noqa: E402
from viz import plot_boundary  # noqa: E402

OUT = HERE / "figures"
KINDS = (("headline", "unconstrained_best_single", "headline (A1 a200x05, best validation)"),
         ("le6", "best_single_le6", "best single <= 6 connections"))


def networks():
    man = json.loads((HERE / "heldout_manifest.json").read_text())
    rep = json.loads((HERE / "heldout_report.json").read_text())
    held = {}
    for ds, t in rep["T1"].items():
        held[t["single"]["run"]] = t["single"]
    for ds, t in rep["T5"].items():
        held[t["best_single_le6"]["run"]] = t["best_single_le6"]
    for ds in ("xor", "spiral", "spiral3"):
        for kind, key, label in KINDS:
            rid = man["selections"][ds][key]
            yield ds, kind, label, rid, held[rid]


def main() -> int:
    OUT.mkdir(exist_ok=True)
    fig, axes = plt.subplots(2, 3, figsize=(13.5, 9))
    for col, ds in enumerate(("xor", "spiral", "spiral3")):
        X_fit, y_fit, X_val, y_val = fit_val(ds)
        X, y = np.vstack([X_fit, X_val]), np.r_[y_fit, y_val]
        for row, (kind, key, label) in enumerate(KINDS):
            _, _, _, rid, h = next(n for n in networks() if n[0] == ds and n[1] == kind)
            genome, _, sel = load_champion(HERE / "runs" / rid)
            net = GenomeNetwork(genome, run_config(HERE / "runs" / rid))
            nodes, conns = complexity(genome)
            title = (f"{ds}: {label}\n{rid}\n{sel['strategy']}, {conns} conns, {nodes} nodes | val "
                     f"{sel['champion']['val_acc']:.3f} | held-out {h['heldout_acc']:.3f}")
            plot_boundary(net.predict, X, y, title=title, out=str(OUT / f"boundary_{ds}_{kind}.png"))
            ax = axes[row, col]
            pad = 0.25
            xx, yy = np.meshgrid(np.linspace(X[:, 0].min() - pad, X[:, 0].max() + pad, 300),
                                 np.linspace(X[:, 1].min() - pad, X[:, 1].max() + pad, 300))
            zz = net.predict(np.c_[xx.ravel(), yy.ravel()]).reshape(xx.shape)
            ax.contourf(xx, yy, zz, levels=[-0.5, 0.5, 1.5], alpha=0.25, colors=["#4C72B0", "#DD8452"])
            for lab, colour in ((0, "#4C72B0"), (1, "#DD8452")):
                pts = X[y == lab]
                ax.scatter(pts[:, 0], pts[:, 1], s=6, c=colour, edgecolors="none", label=f"class {lab}")
            ax.set_title(title, fontsize=8)
            ax.set_aspect("equal")
            ax.set_xticks([])
            ax.set_yticks([])
    axes[0, 0].legend(loc="upper right", frameon=False, fontsize=7)
    fig.suptitle("Frozen Q2 champions: decision regions over the train split (fit + validation points; "
                 "held-out points not drawn)", fontsize=10)
    fig.tight_layout()
    fig.savefig(OUT / "boundaries.png", dpi=120)
    plt.close(fig)
    print(f"wrote {OUT / 'boundaries.png'} and 6 single-network plots")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
