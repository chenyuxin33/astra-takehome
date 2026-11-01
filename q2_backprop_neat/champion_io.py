"""Write and load a run's champion. The only place a champion is unpickled.

A champion is one evaluation snapshot: the genotype as it was inherited at
that evaluation, plus the parameter vector theta its fitness was earned
with. Under Baldwinian inheritance those differ, so the genotype alone is
the wrong network. A run directory therefore holds

    champion.pkl           genotype with theta written in (evaluate this)
    champion_genotype.pkl  the genotype as inherited
    champion_theta.npy     theta
    selection.json         snapshot metadata and the hashes linking all three

`load_champion` raises unless every hash matches, the evaluable genome's
parameters equal theta exactly, and its fit / validation accuracies equal
the recorded ones. evaluate_heldout.py, viz.py, review_demo.py and
audit_run.py all load through it.
"""

from __future__ import annotations

import copy
import hashlib
import json
import pickle
from pathlib import Path

import neat
import numpy as np

from network import GenomeNetwork
from splits import fit_val


class ChampionMismatch(RuntimeError):
    """A champion artifact does not match its selection record."""


def genome_hash(genome) -> str:
    """sha256 over every gene attribute, in canonical order."""
    nodes = [(k, n.bias.hex(), n.activation, n.aggregation, float(n.response).hex())
             for k, n in sorted(genome.nodes.items())]
    conns = [(list(k), c.weight.hex(), bool(c.enabled))
             for k, c in sorted(genome.connections.items())]
    return hashlib.sha256(json.dumps([nodes, conns]).encode()).hexdigest()


def theta_hash(theta) -> str:
    return hashlib.sha256(np.ascontiguousarray(theta, dtype=float).tobytes()).hexdigest()


def file_hash(path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def with_params(genotype, theta, config):
    """A copy of `genotype` with theta written into its genes."""
    genome = copy.deepcopy(genotype)
    net = GenomeNetwork(genome, config)
    net.set_params(theta)
    net.write_back(genome)
    if not np.array_equal(GenomeNetwork(genome, config).get_params(), theta):
        raise ChampionMismatch("write-back did not reproduce theta")
    return genome


def write_champion(run_dir, snap, config, record: dict) -> dict:
    """Write the three champion files and selection.json. Returns the record."""
    run_dir = Path(run_dir)
    champ = with_params(snap.genotype, snap.theta_used, config)
    with (run_dir / "champion.pkl").open("wb") as fh:
        pickle.dump(champ, fh)
    with (run_dir / "champion_genotype.pkl").open("wb") as fh:
        pickle.dump(snap.genotype, fh)
    np.save(run_dir / "champion_theta.npy", snap.theta_used)
    record = dict(record)
    record["files"] = {name: file_hash(run_dir / name) for name in
                       ("champion.pkl", "champion_genotype.pkl", "champion_theta.npy")}
    record["champion_genome_hash"] = genome_hash(champ)
    record["genotype_hash"] = snap.genotype_hash
    record["theta_hash"] = snap.theta_hash
    (run_dir / "selection.json").write_text(json.dumps(record, indent=2))
    return record


def run_config(run_dir):
    """The NEAT config the run itself used (its saved copy)."""
    return neat.Config(neat.DefaultGenome, neat.DefaultReproduction,
                       neat.DefaultSpeciesSet, neat.DefaultStagnation,
                       str(Path(run_dir) / "neat_config.ini"))


def load_champion(run_dir):
    """Return (genome, theta, selection) after verifying every link."""
    run_dir = Path(run_dir)
    sel = json.loads((run_dir / "selection.json").read_text())
    if sel.get("status") != "ok":
        raise ChampionMismatch(f"{run_dir}: selection status {sel.get('status')!r}")
    for name, digest in sel["files"].items():
        if file_hash(run_dir / name) != digest:
            raise ChampionMismatch(f"{run_dir}/{name}: sha256 differs from selection.json")
    with (run_dir / "champion.pkl").open("rb") as fh:
        genome = pickle.load(fh)
    with (run_dir / "champion_genotype.pkl").open("rb") as fh:
        genotype = pickle.load(fh)
    theta = np.load(run_dir / "champion_theta.npy")
    config = run_config(run_dir)

    if theta_hash(theta) != sel["theta_hash"]:
        raise ChampionMismatch("theta hash differs from selection.json")
    if genome_hash(genotype) != sel["genotype_hash"]:
        raise ChampionMismatch("genotype hash differs from selection.json")
    if genome_hash(genome) != sel["champion_genome_hash"]:
        raise ChampionMismatch("champion genome hash differs from selection.json")
    net = GenomeNetwork(genome, config)
    if not np.array_equal(net.get_params(), theta):
        raise ChampionMismatch("champion.pkl parameters differ from champion_theta.npy")
    if genome_hash(with_params(genotype, theta, config)) != sel["champion_genome_hash"]:
        raise ChampionMismatch("champion.pkl is not the genotype with theta written in")

    X_fit, y_fit, X_val, y_val = fit_val(sel["dataset"])
    for split, X, y in (("fit", X_fit, y_fit), ("val", X_val, y_val)):
        acc = net.accuracy(X, y)
        if acc != sel["champion"][f"{split}_acc"]:
            raise ChampionMismatch(
                f"recomputed {split} accuracy {acc} != recorded {sel['champion'][f'{split}_acc']}")
    return genome, theta, sel
