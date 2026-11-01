"""Describe a genome's architecture: nodes, connections, activations.

    python describe.py runs/<run-id>/champion.pkl

Reports the raw genome and the part of it that can affect an output (enabled
connections on a path input -> ... -> output). NEAT keeps disabled genes and
dead-end hidden nodes around, so the raw counts overstate the network.
"""

from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path

from evaluate import config_for, load_config, load_genome

OBS = ["x", "y", "vx", "vy", "ball_x", "ball_y", "ball_vx", "ball_vy",
       "opp_x", "opp_y", "opp_vx", "opp_vy"]
OUT = ["forward", "backward", "jump"]


def describe(genome, config) -> dict:
    gc = config.genome_config
    inputs, outputs = list(gc.input_keys), list(gc.output_keys)
    enabled = [k for k, c in genome.connections.items() if c.enabled]

    # Live = reachable from an input AND can reach an output, over enabled edges.
    fwd, back = {}, {}
    for a, b in enabled:
        fwd.setdefault(a, set()).add(b)
        back.setdefault(b, set()).add(a)

    def reach(start, edges):
        seen, stack = set(start), list(start)
        while stack:
            for n in edges.get(stack.pop(), ()):
                if n not in seen:
                    seen.add(n)
                    stack.append(n)
        return seen

    live_nodes = reach(inputs, fwd) & reach(outputs, back)
    live_conns = [(a, b) for a, b in enabled if a in live_nodes and b in live_nodes]
    hidden = [k for k in genome.nodes if k not in outputs]
    live_hidden = [k for k in hidden if k in live_nodes]

    def name(k):
        if k in inputs:
            return OBS[inputs.index(k)]
        if k in outputs:
            return OUT[outputs.index(k)]
        return f"h{k}"

    return {
        "nodes_total": len(inputs) + len(genome.nodes),
        "inputs": len(inputs), "outputs": len(outputs), "hidden": len(hidden),
        "connections_total": len(genome.connections),
        "connections_enabled": len(enabled),
        "live_hidden": len(live_hidden),
        "live_connections": len(live_conns),
        "inputs_used": sorted({name(a) for a, _ in live_conns if a in inputs},
                              key=OBS.index),
        "activations_all": dict(Counter(n.activation for n in genome.nodes.values())),
        "activations_live": dict(Counter(genome.nodes[k].activation
                                         for k in live_nodes if k in genome.nodes)),
        "output_activations": {name(k): genome.nodes[k].activation for k in outputs},
        "edges": sorted(f"{name(a)} -> {name(b)}  w={genome.connections[(a, b)].weight:+.2f}"
                        for a, b in live_conns),
        "biases": {name(k): round(genome.nodes[k].bias, 3) for k in live_nodes
                   if k in genome.nodes},
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("genome")
    ap.add_argument("--config", default=None)
    args = ap.parse_args()
    path = Path(args.genome)
    d = describe(load_genome(path), load_config(args.config or config_for(path)))
    print(json.dumps(d, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
