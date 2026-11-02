"""Regression and invariant tests for the Q2 refinement infrastructure.

    python test_q2.py

Exits non-zero if any check fails. Runs are small (budgets of a few thousand
steps) and go to a temporary directory; nothing is written under runs/.
Each block names the plan issue it covers. One check briefly creates a
directory inside the repo (so `git status` can see it) and removes it.
"""

from __future__ import annotations

import contextlib
import copy
import csv
import gzip
import io
import json
import pickle
import random
import re
import shutil
import subprocess
import sys
import tempfile
from collections import defaultdict
from pathlib import Path

import neat
import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import main as M  # noqa: E402
import speciation as SP  # noqa: E402
import refine as R  # noqa: E402
from budget import StepBudget  # noqa: E402
from capped_genome import CappedGenome, enabled_count, make_config  # noqa: E402
from champion_io import ChampionMismatch, load_champion, theta_hash  # noqa: E402
from datasets import get_dataset  # noqa: E402
from network import GenomeNetwork  # noqa: E402
from splits import fit_val, split_indices  # noqa: E402

CONFIG = HERE / "neat_config.ini"
SCAFFOLD = "d49f304"
TMP = Path(tempfile.mkdtemp(prefix="q2chk_"))
results: list[bool] = []


def check(name, ok, detail=""):
    results.append(bool(ok))
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}" + (f" — {detail}" if detail else ""))
    return bool(ok)


def section(title):
    print(f"\n{title}")


def config_with(**overrides) -> Path:
    """A copy of the NEAT config with some values replaced."""
    text = CONFIG.read_text()
    for key, value in overrides.items():
        text, n = re.subn(rf"(?m)^({key}\s*=\s*).*$", rf"\g<1>{value}", text)
        assert n == 1, key
    path = TMP / f"cfg_{abs(hash(tuple(sorted(overrides.items()))))}.ini"
    path.write_text(text)
    return path


def run(*argv, quiet=True) -> tuple[int, Path]:
    """main.main in-process; returns (exit code, run dir)."""
    argv = list(argv)
    run_id = argv[argv.index("--run-id") + 1]
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        try:
            code = M.main([*argv, "--runs-dir", str(TMP / "runs"), "--quiet"])
        except SystemExit as e:
            code = e.code
        except Exception as e:                  # main writes failure.json, then re-raises
            code = f"raised {type(e).__name__}"
    if not quiet:
        print(buf.getvalue())
    return code, TMP / "runs" / run_id


def lines(run_dir):
    with gzip.open(run_dir / "evaluations.jsonl.gz", "rt", encoding="utf-8") as fh:
        return [json.loads(l) for l in fh]


def random_genomes(config, n, seed, mutations=25):
    random.seed(seed)
    if getattr(config.genome_config, "innovation_tracker", None) is None:
        config.genome_config.innovation_tracker = neat.InnovationTracker()
    out = []
    for i in range(n):
        g = config.genome_type(i)
        g.configure_new(config.genome_config)
        for _ in range(mutations):
            g.mutate(config.genome_config)
        out.append(g)
    return out


class patched:
    """Temporarily replace an attribute."""
    def __init__(self, obj, name, value):
        self.obj, self.name, self.value = obj, name, value

    def __enter__(self):
        # the raw attribute (vars() on a class keeps staticmethod wrappers intact)
        self.old = vars(self.obj)[self.name] if isinstance(self.obj, type) \
            else getattr(self.obj, self.name)
        setattr(self.obj, self.name, self.value)

    def __exit__(self, *exc):
        setattr(self.obj, self.name, self.old)


# --------------------------------------------------------------------------
section("Issue 1 — forward pass, decision-aligned logit, gradients")
rich = make_config(config_with(activation_mutate_rate=0.5, node_add_prob=0.6,
                               conn_add_prob=0.7))
rng = np.random.default_rng(0)
X = rng.normal(0, 1.2, size=(200, 2))
genomes = random_genomes(rich, 50, seed=1)
same = all(np.array_equal(R.output(GenomeNetwork(g, rich), GenomeNetwork(g, rich).get_params(), X),
                          GenomeNetwork(g, rich).forward(X)) for g in genomes)
hidden = sum(len(GenomeNetwork(g, rich).eval_order) - 1 for g in genomes)
check("refine.output == GenomeNetwork.forward bit for bit on 50 random genomes", same,
      f"{hidden} hidden nodes in total")

out_key = rich.genome_config.output_keys[0]
mismatch = {}
for act in ("sigmoid", "tanh", "relu", "identity"):
    bad = 0
    for g in genomes:
        g2 = copy.deepcopy(g)
        g2.nodes[out_key].activation = act
        net = GenomeNetwork(g2, rich)
        bad += int(np.sum((R.logits(net, net.get_params(), X) > 0) != net.predict(X).astype(bool)))
    mismatch[act] = bad
check("sign(u) > 0 equals predict() for every output activation",
      not any(mismatch.values()), f"mismatches {mismatch}")


def fd_check(act_mode, seed):
    gs = random_genomes(rich, 12, seed=seed)
    worst, n_nonzero, n_rows = 0.0, 0, 0
    r = np.random.default_rng(seed)
    for g in gs:
        for node in g.nodes.values():
            node.activation = act_mode if act_mode != "mixed" else r.choice(["sigmoid", "tanh", "relu"])
        net = GenomeNetwork(g, rich)
        theta = net.get_params() + r.normal(0, 0.3, net.n_params)
        Xs = r.normal(0, 1.0, size=(80, 2))
        pre, _, _ = R._forward(net, theta, Xs)
        # keep only rows where no pre-activation is within 1e-3 of a relu kink
        margin = np.min(np.abs(np.vstack(list(pre.values()))), axis=0) if pre else np.ones(len(Xs))
        Xs = Xs[margin > 1e-3]
        n_rows += len(Xs)
        ys = (r.random(len(Xs)) < 0.5).astype(float)
        _, g_an = R.loss_and_grad(net, theta, Xs, ys)
        h = 1e-6
        g_fd = np.array([(R.loss(net, theta + h * e, Xs, ys) - R.loss(net, theta - h * e, Xs, ys)) / (2 * h)
                         for e in np.eye(len(theta))])
        worst = max(worst, np.max(np.abs(g_an - g_fd)) / max(1e-3, np.max(np.abs(g_an))))
        n_nonzero += int(np.sum(np.abs(g_an) > 1e-8))
    return worst, n_nonzero, n_rows


for mode, seed in (("sigmoid", 11), ("tanh", 12), ("relu", 13), ("mixed", 14)):
    worst, nz, rows = fd_check(mode, seed)
    check(f"finite differences agree: all {mode}", worst < 1e-6,
          f"max relative error {worst:.1e}, {nz} non-zero gradient entries, {rows} rows")

xor = make_config(CONFIG)
X_fit, y_fit, X_val, y_val = fit_val("xor")
g = random_genomes(xor, 1, seed=3, mutations=5)[0]
net = GenomeNetwork(g, xor)
lo, hi = R.param_bounds(net, xor.genome_config)
theta, _ = R.refine(net, X_fit, y_fit, 50, 0.05, lo, hi)
check("50 Adam steps lower the fit-set loss",
      R.loss(net, theta, X_fit, y_fit) < R.loss(net, net.get_params(), X_fit, y_fit),
      f"{R.loss(net, net.get_params(), X_fit, y_fit):.4f} -> {R.loss(net, theta, X_fit, y_fit):.4f}")

# --------------------------------------------------------------------------
section("Issue 2 — hall-of-fame snapshots survive elitism")
pop = neat.Population(xor, seed=4)
evo = M.Evolution(xor, X_fit, y_fit, strategy="lamarck", steps=10, quota=20,
                  budget=StepBudget(10**6), keep_all=True)
pop.run(evo.evaluate, 8)
by_id = defaultdict(list)
for s in evo.snapshots:
    by_id[s.genome_id].append(s)
multi = [v for v in by_id.values() if len({s.theta_hash for s in v}) >= 2]
check("some genome id is evaluated in >= 2 generations with different theta", multi,
      f"{len(multi)} such ids")


def rebuilt(s):
    net = GenomeNetwork(s.genotype, xor)
    net.set_params(s.theta_used)
    acc = net.accuracy(X_fit, y_fit)
    return acc, acc - s.penalty, theta_hash(net.get_params())


ok = all(rebuilt(s) == (s.fit_acc_post, s.fitness, s.theta_hash) for s in evo.hall)
check("every hall snapshot, rebuilt from its own genotype + theta, reproduces its record",
      ok, f"{len(evo.hall)} hall snapshots")
latest_by_id = {}
for s in evo.snapshots:                  # the old way: theta stored by genome id
    latest_by_id[s.genome_id] = s.theta_used
old = multi[0][0]
check("regression: a by-id theta store pairs an old snapshot with a newer theta",
      theta_hash(latest_by_id[old.genome_id]) != old.theta_hash,
      f"genome {old.genome_id}: gen {old.generation} snapshot vs latest of "
      f"{len(by_id[old.genome_id])} evaluations")

# --------------------------------------------------------------------------
section("Issue 3 — champion artifacts and the only loader")
base = ["--dataset", "xor", "--steps", "10", "--budget", "2000", "--seed", "1"]
code_l, run_l = run(*base, "--inherit", "lamarck", "--refine-fraction", "0.2", "--run-id", "L")
code_b, run_b = run(*base, "--inherit", "baldwin", "--refine-fraction", "0.2", "--run-id", "B")
code_b2, run_b2 = run("--dataset", "spiral", "--steps", "30", "--budget", "6000", "--seed", "2",
                      "--inherit", "baldwin", "--refine-fraction", "1.0", "--run-id", "B2")
check("small lamarck / baldwin runs exit 0", (code_l, code_b, code_b2) == (0, 0, 0),
      f"{code_l}, {code_b}, {code_b2}")
for rd in (run_l, run_b, run_b2):
    try:
        load_champion(rd)
        check(f"load_champion verifies {rd.name}", True)
    except ChampionMismatch as e:
        check(f"load_champion verifies {rd.name}", False, str(e))

sel = json.loads((run_b2 / "selection.json").read_text())
cfg_b2 = make_config(run_b2 / "neat_config.ini")
with (run_b2 / "champion_genotype.pkl").open("rb") as fh:    # test-only direct read
    genotype = pickle.load(fh)
theta = np.load(run_b2 / "champion_theta.npy")
Xs, ys, _, _ = fit_val("spiral")
net_geno = GenomeNetwork(genotype, cfg_b2)
net_champ, _, _ = load_champion(run_b2)
net_champ = GenomeNetwork(net_champ, cfg_b2)
check("regression: the Baldwinian genotype is a different network from the refined champion",
      sel["champion"]["steps"] > 0 and not np.array_equal(net_geno.get_params(), theta)
      and R.loss(net_geno, net_geno.get_params(), Xs, ys) != R.loss(net_champ, theta, Xs, ys),
      f"fit accuracy: genotype {net_geno.accuracy(Xs, ys):.3f} vs refined champion "
      f"{net_champ.accuracy(Xs, ys):.3f}")

for name, tamper in (
        ("theta", lambda d: np.save(d / "champion_theta.npy",
                                    np.load(d / "champion_theta.npy") + np.r_[1e-12, np.zeros(len(theta) - 1)])),
        ("genotype", lambda d: (d / "champion_genotype.pkl").write_bytes(
            pickle.dumps(random_genomes(cfg_b2, 1, seed=9)[0]))),
        ("champion", lambda d: (d / "champion.pkl").write_bytes(pickle.dumps(genotype)))):
    d = TMP / f"tamper_{name}"
    shutil.copytree(run_b2, d)
    tamper(d)
    try:
        load_champion(d)
        check(f"tampered {name} file is rejected", False, "loaded without error")
    except ChampionMismatch as e:
        check(f"tampered {name} file is rejected", True, str(e))

q2_files = [p for p in HERE.glob("*.py") if p.name != "test_q2.py"]
loaders = sorted(p.name for p in q2_files if "pickle.load" in p.read_text())
check("pickle.load appears only in champion_io.py", loaders == ["champion_io.py"], str(loaders))

# --------------------------------------------------------------------------
section("Issue 4 — the connection cap")
# growth-heavy: unconstrained, ~20% of evaluations exceed 6 connections within 40 generations
hot = config_with(conn_add_prob=0.9, node_add_prob=0.6, conn_delete_prob=0.0,
                  node_delete_prob=0.0, enabled_mutate_rate=0.3)
grow = ["--dataset", "xor", "--steps", "5", "--refine-fraction", "0.1", "--budget", "2000",
        "--seed", "1", "--config", str(hot)]
capped = make_config(hot, max_conns=6)
random.seed(7)
capped.genome_config.innovation_tracker = neat.InnovationTracker()
pop_c = {}
for i in range(50):
    g = CappedGenome(i)
    g.configure_new(capped.genome_config)
    g.fitness = random.random()
    pop_c[i] = g
worst, next_key = 0, 50
for _ in range(200):
    keys = list(pop_c)
    children = {}
    for _ in range(50):
        a, b = random.sample(keys, 2)
        child = CappedGenome(next_key)
        child.configure_crossover(pop_c[a], pop_c[b], capped.genome_config)
        child.mutate(capped.genome_config)
        child.fitness = random.random()
        children[next_key] = child
        next_key += 1
        worst = max(worst, enabled_count(child))
    pop_c = children
check("200 generations of mutation + crossover never exceed 6 enabled connections",
      worst <= 6, f"max {worst}, repair fired {CappedGenome.repairs} times")

code, rd = run(*grow, "--inherit", "baldwin", "--max-conns", "6", "--run-id", "C")
budget = json.loads((rd / "budget.json").read_text())
sel = json.loads((rd / "selection.json").read_text()) if code == 0 else {}
check("capped run: exit 0, every evaluation <= 6, eligible steps == spent, champion <= 6",
      code == 0 and max(l["conns"] for l in lines(rd)) <= 6
      and budget["eligible_steps"] == budget["spent"] == 2000 and sel["champion"]["conns"] <= 6,
      f"max conns {max(l['conns'] for l in lines(rd))}, repairs {budget['cap_repairs']}")


class Leaky(CappedGenome):
    """A cap that is not enforced: the bug the in-run check exists for."""
    mutate_add_connection = neat.DefaultGenome.mutate_add_connection
    mutate_add_node = neat.DefaultGenome.mutate_add_node

    def _repair(self):
        pass


def leaky_config(path, max_conns=None):
    c = make_config(path, max_conns)
    c.genome_type = Leaky
    return c


with patched(M, "make_config", leaky_config):
    code, rd = run(*grow, "--inherit", "baldwin", "--max-conns", "6", "--run-id", "C_leak")
fail = json.loads((rd / "failure.json").read_text()) if (rd / "failure.json").exists() else {}
check("an over-cap genome reaching evaluation exits 4, failure.json, no champion",
      code == 4 and fail.get("exit_code") == 4 and not (rd / "champion.pkl").exists(),
      fail.get("reason", f"exit {code}"))
try:
    M.select_champion(evo.hall, xor, X_val, y_val, max_conns=1)
    check("selection with no candidate under the cap raises (exit 5)", False)
except M.RunFailure as e:
    check("selection with no candidate under the cap raises (exit 5)", e.code == 5, str(e))

# --------------------------------------------------------------------------
section("Issue 5 — plain-NEAT control and scaffold compatibility")
scaffold = TMP / "scaffold"
scaffold.mkdir()
for f in ("main.py", "network.py", "budget.py", "datasets.py", "neat_config.ini"):
    blob = subprocess.run(["git", "show", f"{SCAFFOLD}:q2_backprop_neat/{f}"], cwd=HERE,
                          capture_output=True, check=True).stdout
    (scaffold / f).write_bytes(blob)
subprocess.run([sys.executable, "main.py", "--dataset", "xor", "--generations", "6",
                "--seed", "3", "--quiet", "--run-id", "compat"], cwd=scaffold,
               capture_output=True, check=True)
with (scaffold / "runs" / "compat" / "fitness_history.csv").open() as fh:
    theirs = [(int(r["generation"]), float(r["best_fitness"]), float(r["mean_fitness"]))
              for r in csv.DictReader(fh)]
X_tr, y_tr, _, _ = get_dataset("xor")        # compatibility only: full train split
fresh = make_config(CONFIG)    # a config carries its node indexer across populations
pop = neat.Population(fresh, seed=3)
evo0 = M.Evolution(fresh, X_tr, y_tr, strategy="none", steps=0, quota=0, budget=StepBudget())
pop.run(evo0.evaluate, 6)
ours = [(h["generation"], h["best_fitness"], h["mean_fitness"]) for h in evo0.history]
check("no-refinement path on the full train split reproduces the scaffold's history",
      ours == theirs, f"{len(theirs)} generations compared")

for argv in (["--inherit", "lamarck", "--steps", "0", "--generations", "5"],
             ["--inherit", "none", "--steps", "10"],
             ["--inherit", "none", "--steps", "0"]):
    try:
        with contextlib.redirect_stderr(io.StringIO()):
            M.parse_args(argv)
        check(f"argparse rejects {' '.join(argv)}", False)
    except SystemExit as e:
        check(f"argparse rejects {' '.join(argv)}", e.code == 2)
code, rd = run("--dataset", "xor", "--inherit", "none", "--steps", "0", "--generations", "5",
               "--run-id", "plain")
b = json.loads((rd / "budget.json").read_text())
check("formal plain-NEAT control: exit 0, zero steps, validation-selected champion",
      code == 0 and b["spent"] == 0 and "val_acc" in json.loads(
          (rd / "selection.json").read_text())["champion"])

# --------------------------------------------------------------------------
section("Issue 6 — inheritance invariants")
ev_l, ev_b = lines(run_l), lines(run_b)
check("lamarck: params after evaluation == theta used, every evaluation",
      all(l["theta_post"] == l["theta_used"] for l in ev_l),
      f"{sum(l['theta_used'] != l['theta_pre'] for l in ev_l)} of {len(ev_l)} changed")
check("baldwin: genome unchanged by evaluation, every evaluation",
      all(l["theta_post"] == l["theta_pre"] and l["genotype_hash_post"] == l["genotype_hash_pre"]
          for l in ev_b),
      f"{sum(l['theta_used'] != l['theta_pre'] for l in ev_b)} of {len(ev_b)} refined away from theta_pre")

frozen = make_config(config_with(
    weight_mutate_rate=0.0, weight_replace_rate=0.0, bias_mutate_rate=0.0,
    bias_replace_rate=0.0, activation_mutate_rate=0.0, enabled_mutate_rate=0.0,
    conn_add_prob=0.0, conn_delete_prob=0.0, node_add_prob=0.0, node_delete_prob=0.0))
for strategy in ("lamarck", "baldwin"):
    pop = neat.Population(frozen, seed=6)
    e = M.Evolution(frozen, X_fit, y_fit, strategy=strategy, steps=10, quota=100,
                    budget=StepBudget(10**6), keep_all=True)
    pop.run(e.evaluate, 2)
    refined, pre = defaultdict(set), defaultdict(set)
    for s in e.snapshots:
        if s.generation == 0:
            n = GenomeNetwork(s.genotype, frozen)
            for ci, key in enumerate(n.conns):
                refined[key].add(float(s.theta_used[ci]))
                pre[key].add(float(s.theta_pre[ci]))
    want, other = (refined, pre) if strategy == "lamarck" else (pre, refined)
    inherited = [(k, c.weight) for s in e.snapshots if s.generation == 1
                 for k, c in s.genotype.connections.items() if c.enabled]
    check(f"{strategy}: offspring weights come from parents' "
          f"{'refined' if strategy == 'lamarck' else 'unrefined'} values",
          all(w in want[k] for k, w in inherited)
          and sum(w not in other[k] for k, w in inherited) > 0,
          f"{len(inherited)} inherited weights, "
          f"{sum(w not in other[k] for k, w in inherited)} absent from the other strategy's set")


def writes_back(strategy, net, genome):
    net.write_back(genome)


def never_writes(strategy, net, genome):
    pass


for strategy, broken in (("baldwin", writes_back), ("lamarck", never_writes)):
    with patched(M, "apply_inheritance", broken):
        code, rd = run(*base, "--inherit", strategy, "--refine-fraction", "0.2",
                       "--run-id", f"broken_{strategy}")
    fail = json.loads((rd / "failure.json").read_text()) if (rd / "failure.json").exists() else {}
    check(f"broken {strategy} inheritance is caught in-run: exit 6, no champion",
          code == 6 and not (rd / "champion.pkl").exists(), fail.get("reason", f"exit {code}"))

# --------------------------------------------------------------------------
section("Budget")
b = json.loads((run_l / "budget.json").read_text())
check("spend == limit == sum of per-generation charges == sum of logged steps",
      b["spent"] == 2000 == sum(b["per_generation"]) == sum(l["steps"] for l in ev_l)
      and b["refinements"] == sum(l["refined"] for l in ev_l), b["summary"])
code, rd = run(*base, "--inherit", "lamarck", "--refine-fraction", "0.2", "--generations", "20",
               "--run-id", "over")
check("an allocation that cannot fit is refused before starting (exit 2, no run dir)",
      code == 2 and not rd.exists())
with patched(M, "StepBudget", lambda limit: StepBudget(limit - 50)):
    code, rd = run(*base, "--inherit", "lamarck", "--refine-fraction", "0.2", "--run-id", "short")
b = json.loads((rd / "budget.json").read_text())
check("a budget smaller than planned fails in-run: exit 3, never over the limit, no champion",
      code == 3 and b["spent"] <= b["limit"] and not (rd / "champion.pkl").exists(),
      f"{b['summary']}")
check("budget.py and datasets.py unchanged since the scaffold",
      subprocess.run(["git", "diff", "--quiet", SCAFFOLD, "--", "budget.py", "datasets.py"],
                     cwd=HERE).returncode == 0)

# --------------------------------------------------------------------------
section("Issue 7 — held-out isolation, splits, determinism")
# The real held-out arrays are never taken here (until the Gate C disclosure correction a
# train / held-out overlap check did take them; that assertion now runs once, in
# evaluate_heldout.py). The split recipe is checked through datasets.py's own constants.
import datasets as DS  # noqa: E402
fit_idx, val_idx = split_indices("spiral")
n_train = 2 * DS.N_PER_CLASS - int(2 * DS.N_PER_CLASS * DS.TEST_FRACTION)
check("fit and validation indices are disjoint and cover the train split (size from the recipe)",
      not set(fit_idx) & set(val_idx) and sorted(np.r_[fit_idx, val_idx].tolist()) == list(range(n_train)),
      f"{len(fit_idx)} fit / {len(val_idx)} validation of {n_train} train points")
all_py = sorted(HERE.glob("*.py"))
readers = sorted(p.name for p in all_py
                 if re.search(r"\b[Xy]_test\b|\b[Xy]_te\b", p.read_text()))
check("only datasets.py / evaluate_heldout.py name the held-out arrays (tests included)",
      set(readers) <= {"datasets.py", "evaluate_heldout.py"}, str(readers))


def keys(obj):
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield k
            yield from keys(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from keys(v)


leaks = []
for f in run_l.iterdir():
    if f.suffix == ".json" and f.name != "run_meta.json":
        leaks += [k for k in keys(json.loads(f.read_text())) if re.search("held|test", k, re.I)]
    if f.suffix == ".csv":
        leaks += [k for k in f.read_text().splitlines()[0].split(",") if re.search("held|test", k, re.I)]
check("run artifacts contain no held-out field", not leaks, str(leaks))

code, rd = run(*base, "--inherit", "lamarck", "--refine-fraction", "0.2", "--run-id", "L_again")
same = all((run_l / f).read_bytes() == (rd / f).read_bytes()
           for f in ("fitness_history.csv", "evaluations.jsonl.gz", "selection.json",
                     "champion.pkl", "champion_theta.npy"))
check("same seed, same command: identical history, evaluations, selection and champion", same)
code, rd = run(*base, "--inherit", "lamarck", "--refine-fraction", "0.2", "--run-id", "L")
check("an existing run directory is never overwritten (exit 2)", code == 2)

# --------------------------------------------------------------------------
section("Gate B amendment — ranking rules, exact spend, pre-run metadata")
expected, seen = [], set()
for s_ in sorted(evo.snapshots, key=lambda s_: (-s_.fitness, s_.generation, s_.genome_id)):
    if (s_.genotype_hash, s_.theta_hash) not in seen:
        seen.add((s_.genotype_hash, s_.theta_hash))
        expected.append(s_)
check("hall of fame == top 10 distinct phenotypes by (fitness desc, generation, id), recomputed",
      [id(x) for x in evo.hall] == [id(x) for x in expected[:10]],
      f"from {len(evo.snapshots)} snapshots")

code, rd = run(*base, "--inherit", "lamarck", "--refine-fraction", "0.2", "--lam", "0.004",
               "--run-id", "lam")
ev = lines(rd)
check("NEAT fitness is exactly fit accuracy - lam * conns (no loss tie-break), every evaluation",
      code == 0 and all(l["fitness"] == l["fit_acc_post"] - l["penalty"]
                        and l["penalty"] == 0.004 * l["conns"] for l in ev),
      f"{len(ev)} evaluations, lam 0.004")
with (rd / "fitness_history.csv").open() as fh:
    hist = list(csv.DictReader(fh))
best_by_gen = defaultdict(lambda: float("-inf"))
for l in ev:
    best_by_gen[l["generation"]] = max(best_by_gen[l["generation"]], l["fitness"])
check("history best_fitness == max logged fitness in each generation",
      all(float(h["best_fitness"]) == best_by_gen[int(h["generation"])] for h in hist))
quota = json.loads((rd / "args.json").read_text())["quota"]
by_gen = defaultdict(list)
for l in ev:
    by_gen[l["generation"]].append(l)
rule_ok = all({l["genome_id"] for l in g if l["refined"]} ==
              {l["genome_id"] for l in sorted(g, key=lambda l: (-l["fit_acc_pre"], l["fit_loss_pre"],
                                                                 l["genome_id"]))[:quota]}
              for g in by_gen.values())
check("refined genomes == top quota by (unrefined acc desc, unrefined loss, id), every generation",
      rule_ok and all(sum(l["refined"] for l in g) == quota for g in by_gen.values()),
      f"quota {quota}, {len(by_gen)} generations")
with (rd / "hall_of_fame.csv").open() as fh:
    hall_rows = list(csv.DictReader(fh))
pick = max(hall_rows, key=lambda r: (float(r["val_acc"]), -int(r["conns"]),
                                     -int(r["generation"]), -int(r["genome_id"])))
sel = json.loads((rd / "selection.json").read_text())
check("champion == hall row with max (val acc, -conns, -generation, -id), recomputed from csv",
      (int(pick["generation"]), int(pick["genome_id"])) ==
      (sel["champion"]["generation"], sel["champion"]["genome_id"]))

b = json.loads((run_l / "budget.json").read_text())
planned = json.loads((run_l / "args.json").read_text())["steps_planned"]
check("successful run: spent == planned == per-generation sum == per-evaluation sum",
      b["spent"] == planned == b["planned"] == sum(b["per_generation"]) == b["logged_steps"]
      == sum(l["steps"] for l in ev_l), f"{b['spent']:,} steps")

real_evaluate = M.Evolution.evaluate


def drops_one(self, genomes, config):
    return real_evaluate(self, list(genomes)[:-1], config)


with patched(M.Evolution, "evaluate", drops_one):
    code, rd = run("--dataset", "xor", "--steps", "10", "--budget", "3000", "--seed", "1",
                   "--inherit", "baldwin", "--refine-fraction", "1.0", "--run-id", "short_pop")
fail = json.loads((rd / "failure.json").read_text()) if (rd / "failure.json").exists() else {}
check("regression: fewer genomes than the quota reach evaluation -> exit 8, no champion",
      code == 8 and not (rd / "champion.pkl").exists(), fail.get("reason", f"exit {code}"))

real_run = neat.Population.run
with patched(neat.Population, "run", lambda self, f, n=None: real_run(self, f, n - 1)):
    code, rd = run(*base, "--inherit", "lamarck", "--refine-fraction", "0.2", "--run-id", "stopped")
fail = json.loads((rd / "failure.json").read_text()) if (rd / "failure.json").exists() else {}
check("a run that stops a generation early (spent < planned) -> exit 8, no champion",
      code == 8 and not (rd / "champion.pkl").exists(), fail.get("reason", f"exit {code}"))

inside = HERE / f"_q2chk_meta_{TMP.name}"        # inside the repo, so git status sees it
try:
    with contextlib.redirect_stdout(io.StringIO()):
        code = M.main([*base, "--inherit", "lamarck", "--refine-fraction", "0.2", "--quiet",
                       "--runs-dir", str(inside), "--run-id", "m"])
    dirty = json.loads((inside / "m" / "run_meta.json").read_text())["git_dirty"]
    after = M.run_meta()["git_dirty"]          # the old order: called once files exist
    check("run_meta.json records the pre-run tree: no entry for the run's own directory",
          code == 0 and not any(inside.name in d for d in dirty)
          and any(inside.name in d for d in after),
          f"{len(dirty)} dirty entries recorded; called after the run it would list "
          f"{[d for d in after if inside.name in d]}")
finally:
    shutil.rmtree(inside, ignore_errors=True)

# --------------------------------------------------------------------------
section("Packaging — compressed evaluation logs reach the submission tarball")
pkg = TMP / "pkg"
(pkg / "q2_backprop_neat" / "runs").mkdir(parents=True)
shutil.copy(HERE.parent / "package_submission.sh", pkg)
shutil.copytree(run_l, pkg / "q2_backprop_neat" / "runs" / "L")
(pkg / "q2_backprop_neat" / "report.md").write_text("report\n")
out = subprocess.run(["bash", "package_submission.sh"], cwd=pkg, capture_output=True, text=True)
tars = list(pkg.glob("astra_submission_*.tar.gz"))
members = subprocess.run(["tar", "-tzf", str(tars[0])], capture_output=True, text=True).stdout \
    if tars else ""
gz_member = [m for m in members.splitlines() if m.endswith("q2_backprop_neat/runs/L/evaluations.jsonl.gz")]
logs_line = [l for l in out.stdout.splitlines() if l.strip().startswith("logs:")]
check("package_submission.sh puts runs/*/evaluations.jsonl.gz in the tarball",
      out.returncode == 0 and len(tars) == 1 and len(gz_member) == 1, str(gz_member))
if gz_member:
    blob = subprocess.run(["tar", "-xzOf", str(tars[0]), gz_member[0]], capture_output=True).stdout
    check("the archived log is byte-identical to the run's and decompresses to its evaluations",
          blob == (run_l / "evaluations.jsonl.gz").read_bytes()
          and len(gzip.decompress(blob).splitlines()) == len(ev_l), f"{len(ev_l)} lines")
n_logs = sum(f.name.endswith((".csv", ".jsonl", ".jsonl.gz")) for f in run_l.iterdir())
check(f"its log count includes the compressed log ({n_logs} logs in the run, one of them .jsonl.gz)",
      logs_line and logs_line[0].split()[1] == str(n_logs) and "jsonl.gz" in logs_line[0],
      logs_line[0].strip() if logs_line else "no logs line")

# --------------------------------------------------------------------------
section("Speciation — static is native neat-python, adaptive threshold chosen before commit")
PILOT = HERE / "runs"
crash_args = ["--dataset", "spiral", "--inherit", "lamarck", "--steps", "50",
              "--refine-fraction", "0.2", "--lr", "0.3", "--lam", "0", "--seed", "100"]
code, rd = run(*crash_args, "--speciation", "static", "--run-id", "sp_static_crash")
old = PILOT / "pilot2_lam0_a50x20_lamarck_spiral_s100"
fail = json.loads((rd / "failure.json").read_text())
check("static: lamarck/spiral/s100 reproduces the pilot 2 crash, byte-identical evaluation log",
      code == "raised RuntimeError"
      and fail["reason"] == json.loads((old / "failure.json").read_text())["reason"]
      and (rd / "evaluations.jsonl.gz").read_bytes() == (old / "evaluations.jsonl.gz").read_bytes(),
      fail["reason"][:70])
peak = max(int(r["species"]) for r in csv.DictReader((rd / "speciation.csv").open()))
check("static crash run logs the species blow-up before it", peak > 50, f"peak {peak} species")

code, rd = run(*[a if a != "lamarck" else "baldwin" for a in crash_args], "--speciation", "static",
               "--run-id", "sp_static_ok")
old = PILOT / "pilot2_lam0_a50x20_baldwin_spiral_s100"
same = [f for f in ("evaluations.jsonl.gz", "fitness_history.csv", "selection.json",
                    "hall_of_fame.csv", "champion.pkl", "champion_theta.npy", "budget.json")
        if (rd / f).read_bytes() == (old / f).read_bytes()]
check("static: the matching baldwin pilot 2 run is reproduced byte for byte", code == 0 and len(same) == 7,
      f"{len(same)}/7 files identical")

code_a, rd_a = run(*crash_args, "--speciation", "adaptive", "--run-id", "sp_adapt")
code_a2, rd_a2 = run(*crash_args, "--speciation", "adaptive", "--run-id", "sp_adapt2")
rows_a = list(csv.DictReader((rd_a / "speciation.csv").open()))
hist_a = list(csv.DictReader((rd_a / "fitness_history.csv").open()))
b = json.loads((rd_a / "budget.json").read_text())
check("adaptive: same case completes, pop 100 every generation, spent == planned == 30,000",
      code_a == 0 and all(int(h["pop"]) == 100 for h in hist_a) and len(hist_a) == 30
      and b["spent"] == b["planned"] == 30000, b["summary"])
check("adaptive: every committed partition has at most 12 species",
      all(int(r["species"]) <= 12 for r in rows_a),
      f"max {max(int(r['species']) for r in rows_a)}, T {rows_a[0]['threshold']} -> {rows_a[-1]['threshold']}")
check("adaptive: two runs are byte-identical",
      code_a2 == 0 and all((rd_a / f).read_bytes() == (rd_a2 / f).read_bytes()
                           for f in ("evaluations.jsonl.gz", "fitness_history.csv", "speciation.csv",
                                     "selection.json", "champion.pkl")))

# adjustment happens before the partition is committed
frag = make_config(config_with(compatibility_threshold=0.01))
SP.configure(frag, "static")
native = neat.Population(frag, seed=5)
n_native = len(native.species.species)
for g in native.population.values():
    g.fitness = 0.5
try:
    native.reproduction.reproduce(frag, native.species, frag.pop_size, 0)
    check("native at T=0.01: reproduce fails on the committed partition", False)
except RuntimeError as e:
    check("native at T=0.01: reproduce fails on the committed partition",
          "Configuration conflict" in str(e), f"{n_native} species")
frag = make_config(config_with(compatibility_threshold=0.01))
SP.configure(frag, "adaptive")
adapt = neat.Population(frag, seed=5)
row = adapt.species.rows[0]
members = [gid for s_ in adapt.species.species.values() for gid in s_.members]
check("adaptive at T=0.01: threshold raised before the first commit, <= 12 species",
      row["threshold_start"] == 0.01 and row["threshold"] > 0.01 and row["candidates_tried"] > 1
      and len(adapt.species.species) <= 12,
      f"T 0.01 -> {row['threshold']:.4g} in {row['candidates_tried']} dry runs, "
      f"{len(adapt.species.species)} species")
check("every genome is in exactly one committed species",
      sorted(members) == sorted(adapt.population))
for g in adapt.population.values():
    g.fitness = 0.5
try:
    adapt.reproduction.reproduce(frag, adapt.species, frag.pop_size, 0)
    check("adaptive at T=0.01: reproduce succeeds on the committed partition", True)
except RuntimeError as e:
    check("adaptive at T=0.01: reproduce succeeds on the committed partition", False, str(e))

low = make_config(CONFIG)
SP.configure(low, "adaptive")
p_low = neat.Population(low, seed=5)
r0 = p_low.species.rows[0]
check("adaptive from below: one species at T=3 -> threshold lowered until >= 4",
      r0["threshold"] < 3.0 and r0["species"] >= 4 and not r0["below_band"],
      f"T {r0['threshold']:.4g}, {r0['species']} species, {r0['candidates_tried']} dry runs")
over = make_config(CONFIG)
SP.configure(over, "adaptive", band=(4, 5), step=50.0)
p_over = neat.Population(over, seed=5)
r0 = p_over.species.rows[0]
check("adaptive overshoot (a step past the band top) is undone: previous T kept, below band",
      r0["threshold"] == 3.0 and r0["species"] < 4 and r0["below_band"] and r0["candidates_tried"] == 2,
      f"{r0['species']} species at T {r0['threshold']}")

# continuing species keep their native objects and histories
ss = adapt.species
before = {sid: (s_, list(s_.fitness_history), s_.created, s_.last_improved)
          for sid, s_ in ss.species.items()}
ss.speciate(frag, adapt.population, 1)
kept = [sid for sid in before if sid in ss.species]
check("re-speciation keeps native keys, Species objects and histories of continuing species",
      kept and all(ss.species[sid] is before[sid][0]
                   and (list(ss.species[sid].fitness_history), ss.species[sid].created,
                        ss.species[sid].last_improved) == before[sid][1:] for sid in kept),
      f"{len(kept)} continuing species")

# dry runs are pure
pure = make_config(config_with(compatibility_threshold=0.5))
SP.configure(pure, "static")
pp = neat.Population(pure, seed=8)
state = (random.getstate(), repr(pp.species.indexer), pure.species_set_config.compatibility_threshold,
         {sid: (s_.representative.key, sorted(s_.members), list(s_.fitness_history))
          for sid, s_ in pp.species.species.items()})
for t in (0.2, 0.5, 1.0, 3.0, 10.0):
    SP.dry_partition(pp.species, pp.population, pure, t)
after = (random.getstate(), repr(pp.species.indexer), pure.species_set_config.compatibility_threshold,
         {sid: (s_.representative.key, sorted(s_.members), list(s_.fitness_history))
          for sid, s_ in pp.species.species.items()})
check("dry runs leave random state, species indexer, Species objects and config untouched",
      state == after)
fidelity = []
for t in (0.2, 0.5, 1.0, 3.0, 10.0):
    clone_cfg = make_config(config_with(compatibility_threshold=0.5))
    SP.configure(clone_cfg, "static")
    pc = neat.Population(clone_cfg, seed=8)
    pred = SP.dry_partition(pc.species, pc.population, clone_cfg, t)
    clone_cfg.species_set_config.compatibility_threshold = t
    neat.DefaultSpeciesSet.speciate(pc.species, clone_cfg, pc.population, 1)
    native_parts = [sorted(s_.members) for _, s_ in sorted(pc.species.species.items())]
    fidelity.append(sorted(map(sorted, pred)) == sorted(native_parts))
check("dry run == native speciation partition at 5 thresholds (from a non-empty species set)",
      all(fidelity), str(fidelity))

# no-adjustment equivalence: adaptive with a band it never leaves == native static
class Capture(neat.reporting.BaseReporter):
    def __init__(self):
        self.gens = []

    def end_generation(self, config, population, species_set):
        self.gens.append((
            {sid: (sorted(s_.members), s_.created, s_.last_improved, list(s_.fitness_history),
                   s_.representative.key) for sid, s_ in species_set.species.items()},
            list(species_set.species), {gid: M.genome_hash(g) for gid, g in population.items()}))


def evolve_capture(mode, strategy, dataset, seed, gens=30):
    cfg = make_config(CONFIG)
    SP.configure(cfg, mode, band=(1, 50), run_seed=seed)
    spawns = []
    real = neat.DefaultReproduction.compute_spawn
    def spy(*a):
        out = real(*a)
        spawns.append(list(out))
        return out
    Xf, yf, _, _ = fit_val(dataset)
    with patched(neat.DefaultReproduction, "compute_spawn", staticmethod(spy)):
        pop = neat.Population(cfg, seed=seed)
        cap = Capture()
        pop.add_reporter(cap)
        e = M.Evolution(cfg, Xf, yf, strategy=strategy, steps=50, quota=20,
                        budget=StepBudget(30000), lr=0.3)
        pop.run(e.evaluate, gens)
    return cap.gens, spawns, e.history, pop.species.rows


for strategy, dataset, seed in (("baldwin", "spiral", 100), ("lamarck", "xor", 101)):
    gs, sps, hs, rs = evolve_capture("static", strategy, dataset, seed)
    ga, spa, ha, ra = evolve_capture("adaptive", strategy, dataset, seed)
    never = all(r["threshold"] == 3.0 and r["candidates_tried"] == 1 for r in ra)
    check(f"no-adjustment equivalence ({strategy}/{dataset}/s{seed}): 30 generations of partitions, "
          "histories, species order, spawn counts, offspring ids and genomes, history and speciation "
          "log identical", never and gs == ga and sps == spa and hs == ha and rs == ra,
          f"threshold never adjusted: {never}; max species {max(r['species'] for r in rs)}")
code_s, rd_s = run("--dataset", "xor", "--inherit", "lamarck", "--steps", "50", "--refine-fraction",
                   "0.2", "--lr", "0.3", "--seed", "101", "--speciation", "static", "--run-id", "eq_s")
code_w, rd_w = run("--dataset", "xor", "--inherit", "lamarck", "--steps", "50", "--refine-fraction",
                   "0.2", "--lr", "0.3", "--seed", "101", "--speciation", "adaptive",
                   "--species-band", "1", "50", "--run-id", "eq_a")
files = ("evaluations.jsonl.gz", "fitness_history.csv", "speciation.csv", "budget.json",
         "hall_of_fame.csv", "selection.json", "champion.pkl", "champion_genotype.pkl",
         "champion_theta.npy")
check("no-adjustment equivalence through main: all run artifacts byte-identical",
      code_s == code_w == 0 and all((rd_s / f).read_bytes() == (rd_w / f).read_bytes() for f in files),
      f"{sum((rd_s / f).read_bytes() == (rd_w / f).read_bytes() for f in files)}/{len(files)} files")

# fail-loud paths
code, rd = run(*base, "--inherit", "lamarck", "--refine-fraction", "0.2",
               "--config", str(config_with(compatibility_threshold=0.01)),
               "--threshold-bounds", "0.005", "0.01", "--run-id", "sp_cap")
fail = json.loads((rd / "failure.json").read_text()) if (rd / "failure.json").exists() else {}
check("threshold cap reached above the band -> exit 9 at speciation, no champion",
      code == 9 and not (rd / "champion.pkl").exists(), fail.get("reason", f"exit {code}"))
with patched(SP.AdaptiveSpeciesSet, "choose_threshold",
             lambda self, config, population: (0.01, len(SP.dry_partition(self, population, config, 0.01)),
                                               1, False)):
    code, rd = run(*base, "--inherit", "lamarck", "--refine-fraction", "0.2", "--run-id", "sp_unsafe")
fail = json.loads((rd / "failure.json").read_text()) if (rd / "failure.json").exists() else {}
check("an unsafe committed partition is stopped at post_evaluate -> exit 9, no champion",
      code == 9 and "before reproduce" in fail.get("reason", "") and not (rd / "champion.pkl").exists(),
      fail.get("reason", f"exit {code}"))
with patched(SP, "dry_partition", lambda *a: [[0]]):
    code, rd = run(*base, "--inherit", "lamarck", "--refine-fraction", "0.2", "--run-id", "sp_mismatch")
check("a dry run that disagrees with native speciation -> exit 10, no champion",
      code == 10 and not (rd / "champion.pkl").exists())
code, _ = run(*base, "--inherit", "lamarck", "--species-band", "4", "60", "--run-id", "sp_band")
check("a band above pop_size // max(elitism, min_species_size) is refused (exit 2)", code == 2)

# decomposition, sampling, logging, isolation
gs_ = random_genomes(rich, 40, seed=21, mutations=30)
errs = [abs(sum(SP.decompose(a, b, rich.genome_config).values()) - a.distance(b, rich.genome_config))
        for a in gs_ for b in gs_[:5] if a is not b][:200]
check("distance components sum to neat-python's genome.distance (200 pairs)",
      max(errs) < 1e-12, f"max error {max(errs):.1e}")
pairs = SP.sample_pairs(range(100), 7, 3)
check("pair sampling: 500 distinct pairs, deterministic, independent of neat's random",
      len(set(pairs)) == 500 and pairs == SP.sample_pairs(range(100), 7, 3)
      and pairs != SP.sample_pairs(range(100), 7, 4))
lo_t, hi_t = 0.5, 100.0
complete = all(all(v != "" for v in r.values()) and lo_t <= float(r["threshold"]) <= hi_t
               for r in rows_a)
check("speciation.csv rows complete, thresholds within bounds", complete and len(rows_a) == 31,
      f"{len(rows_a)} rows, columns {len(rows_a[0])}")
src = (HERE / "speciation.py").read_text()
check("speciation.py imports neither splits nor datasets",
      not re.search(r"^\s*(from|import)\s+(splits|datasets)\b", src, re.M))

# artifacts in both modes
for rd_ in (rd_s, rd_a):
    try:
        load_champion(rd_)
        ok_ = subprocess.run([sys.executable, str(HERE / "viz.py"), "--run", str(rd_),
                              "--out", str(TMP / f"{rd_.name}.png")], capture_output=True).returncode == 0
        check(f"load_champion and viz.py work on {rd_.name}", ok_)
    except ChampionMismatch as e:
        check(f"load_champion and viz.py work on {rd_.name}", False, str(e))


def rebuild(rd_, new_id):
    a = json.loads((rd_ / "args.json").read_text())
    argv = ["--dataset", a["dataset"], "--inherit", a["inherit"], "--steps", str(a["steps"]),
            "--refine-fraction", str(a["refine_fraction"]), "--budget", str(a["budget"]),
            "--lam", str(a["lam"]), "--lr", str(a["lr"]), "--hall-size", str(a["hall_size"]),
            "--seed", str(a["seed"]), "--speciation", a["speciation"],
            "--species-band", *map(str, a["species_band"]), "--threshold-step", str(a["threshold_step"]),
            "--threshold-bounds", *map(str, a["threshold_bounds"]),
            "--config", str(rd_ / "neat_config.ini"), "--run-id", new_id]
    if a["generations"] is not None:
        argv += ["--generations", str(a["generations"])]
    if a["max_conns"] is not None:
        argv += ["--max-conns", str(a["max_conns"])]
    return run(*argv)


for rd_ in (rd_s, rd_a):
    code, rb = rebuild(rd_, rd_.name + "_rebuilt")
    same = [f for f in ("evaluations.jsonl.gz", "fitness_history.csv", "speciation.csv",
                        "selection.json") if (rb / f).read_bytes() == (rd_ / f).read_bytes()]
    check(f"rerun rebuilt from {rd_.name}'s args.json + neat_config.ini is byte-identical",
          code == 0 and len(same) == 4, f"{len(same)}/4 files")

# --------------------------------------------------------------------------
section("A2 — shuffled Lamarckian control (--inherit shuffled)")
import shuffle as SH  # noqa: E402

A2 = ["--steps", "200", "--refine-fraction", "0.05", "--lr", "0.1", "--seed", "900"]
SKIP = {"run_meta.json"}                 # commit and dirty state differ by construction


def same_artifacts(d1, d2, drop_args=("runs_dir",)):
    """Names of differing files (args.json compared without drop_args)."""
    names = sorted({f.name for f in d1.iterdir()} | {f.name for f in d2.iterdir()})
    diff = []
    for n in names:
        if n in SKIP:
            continue
        if not ((d1 / n).exists() and (d2 / n).exists()):
            diff.append(n)
        elif n == "args.json":
            a1, a2 = (json.loads((d / n).read_text()) for d in (d1, d2))
            if {k: v for k, v in a1.items() if k not in drop_args} != \
                    {k: v for k, v in a2.items() if k not in drop_args}:
                diff.append(n)
        elif (d1 / n).read_bytes() != (d2 / n).read_bytes():
            diff.append(n)
    return diff


# existing lamarck / baldwin behaviour is unchanged: committed formal runs reproduce
for rid in ("a1_a200x05_lamarck_xor_s0", "a1_a200x05_baldwin_spiral_s0"):
    ref = HERE / "runs" / rid
    a = json.loads((ref / "args.json").read_text())
    code, rd = run("--dataset", a["dataset"], "--inherit", a["inherit"], "--steps", str(a["steps"]),
                   "--refine-fraction", str(a["refine_fraction"]), "--lr", str(a["lr"]),
                   "--seed", str(a["seed"]), "--speciation", a["speciation"], "--run-id", rid)
    diff = same_artifacts(ref, rd)
    check(f"committed {rid} rerun with this code: every artifact byte-identical (run_meta aside)",
          code == 0 and not diff, f"differs: {diff}" if diff else
          f"{len(list(ref.iterdir())) - 1} files")

# and static lamarck / baldwin match the pre-A2 code (200f65e) byte for byte
old_code = TMP / "code_200f65e"
old_code.mkdir()
for f in subprocess.run(["git", "ls-tree", "--name-only", "200f65e", "--", "."], cwd=HERE,
                        capture_output=True, text=True, check=True).stdout.split():
    name = Path(f).name
    if name.endswith(".py") or name == "neat_config.ini":
        (old_code / name).write_bytes(subprocess.run(
            ["git", "show", f"200f65e:q2_backprop_neat/{name}"], cwd=HERE,
            capture_output=True, check=True).stdout)
for strat in ("lamarck", "baldwin"):
    argv = ["--dataset", "spiral", "--inherit", strat, *A2, "--budget", "6000",
            "--speciation", "static", "--config", str(CONFIG)]
    subprocess.run([sys.executable, "main.py", *argv, "--quiet", "--runs-dir", str(TMP / "old_runs"),
                    "--run-id", f"st_{strat}"], cwd=old_code, capture_output=True, check=True)
    code, rd = run(*argv, "--run-id", f"st_{strat}")
    diff = same_artifacts(TMP / "old_runs" / f"st_{strat}", rd)
    check(f"static {strat}: pre-A2 code and this code give byte-identical artifacts",
          code == 0 and not diff, f"differs: {diff}" if diff else "")

# the six A2 arms share generation 0; shuffled scores exactly as lamarck
arms = {}
for reg in ("adaptive", "static"):
    for strat in ("lamarck", "baldwin", "shuffled"):
        code, rd = run("--dataset", "xor", "--inherit", strat, *A2, "--budget", "6000",
                       "--speciation", reg, "--run-id", f"arm_{reg}_{strat}")
        arms[(reg, strat)] = (code, rd)
check("small runs of all six A2 arms exit 0", all(c == 0 for c, _ in arms.values()),
      str({k: c for k, (c, _) in arms.items()}))
GEN0 = ("generation", "genome_id", "refined", "steps", "genotype_hash_pre", "theta_pre", "theta_used",
        "conns", "nodes", "output_activation", "fit_acc_pre", "fit_acc_post", "fit_loss_pre",
        "fit_loss_post", "penalty", "fitness")
gen0 = {k: [tuple(l[f] for f in GEN0) for l in lines(rd) if l["generation"] == 0]
        for k, (_, rd) in arms.items()}
check("generation 0 (population, refinement choice, theta used, fitness) identical in all six arms",
      len(gen0[("adaptive", "lamarck")]) == 100 and len(set(map(tuple, gen0.values()))) == 1)
ev_s = lines(arms[("adaptive", "shuffled")][1])
ev_l2 = lines(arms[("adaptive", "lamarck")][1])
g0s, g0l = ([l for l in e if l["generation"] == 0] for e in (ev_s, ev_l2))
check("shuffled: fitness == lamarck's unshuffled refined fitness; only the write-back differs",
      all(a["fitness"] == b["fitness"] and a["theta_used"] == b["theta_used"] for a, b in zip(g0s, g0l))
      and all((a["theta_post"] != b["theta_post"]) == (a["refined"] and a["shuffle"]["values_changed"] > 0)
              for a, b in zip(g0s, g0l)),
      f"{sum(a['refined'] for a in g0s)} refined at generation 0")
check("lamarck / baldwin logs carry no shuffle fields; shuffled logs carry them on every line",
      not any("shuffle" in l for l in ev_l2 + lines(arms[("adaptive", "baldwin")][1]))
      and all({"shuffle", "theta_inherited", "theta_used_values", "fit_acc_inherited"} <= set(l)
              for l in ev_s))

# the write-back is the specified derangement, recomputed gene by gene
cfg_s = make_config(CONFIG)
SP.configure(cfg_s, "adaptive", run_seed=900)
pop_s = neat.Population(cfg_s, seed=900)
log = io.StringIO()
e_s = M.Evolution(cfg_s, X_fit, y_fit, strategy="shuffled", steps=200, quota=5,
                  budget=StepBudget(10**6), lr=0.1, keep_all=True, log_fh=log, run_seed=900)
e_s.evaluate(list(pop_s.population.items()), cfg_s)
recs = {l["genome_id"]: l for l in map(json.loads, log.getvalue().splitlines())}
snaps = {s.genome_id: s for s in e_s.snapshots}
bad, n_ref = [], 0
for gid, s in snaps.items():
    g, rec = pop_s.population[gid], recs[gid]
    if not rec["refined"]:
        if M.genome_hash(g) != s.genotype_hash:
            bad.append((gid, "unrefined genome changed"))
        continue
    n_ref += 1
    net0 = GenomeNetwork(s.genotype, cfg_s)
    used, k = s.theta_used, len(net0.weights)
    pw, pb = rec["shuffle"]["perm_weights"], rec["shuffle"]["perm_biases"]
    for i, key in enumerate(net0.conns):
        if g.connections[key].weight != used[pw[i]]:
            bad.append((gid, "weight", key))
    for j, n in enumerate(net0.node_keys):
        if g.nodes[n].bias != used[k + pb[j]]:
            bad.append((gid, "bias", n))
    for key, c in s.genotype.connections.items():          # outside theta: untouched
        if not c.enabled and g.connections[key].weight != c.weight:
            bad.append((gid, "disabled weight", key))
        if g.connections[key].enabled != c.enabled:
            bad.append((gid, "enabled", key))
    for n, ng in s.genotype.nodes.items():
        h = g.nodes[n]
        if (h.response, h.time_constant, h.activation, h.aggregation) != \
                (ng.response, ng.time_constant, ng.activation, ng.aggregation) or h.response != 1.0:
            bad.append((gid, "node attribute", n))
        if n not in net0.node_keys and h.bias != ng.bias:
            bad.append((gid, "unrefined bias", n))
    if rec["theta_used_values"] != list(map(float, used)):
        bad.append((gid, "logged theta_used_values"))
check("inherited genes == theta_used under the logged permutations, gene by gene; everything "
      "outside theta (disabled weights, unused biases, response, time constant, activation, "
      "enabled) untouched; unrefined genomes unchanged", n_ref == 5 and not bad,
      f"{n_ref} refined, problems {bad[:3]}")

# group semantics on synthetic vectors
ok_ms, ok_sep = True, True
for k_, m_ in ((2, 1), (5, 3), (9, 6), (3, 0), (0, 4)):
    th = np.r_[np.arange(1.0, k_ + 1), -np.arange(1.0, m_ + 1)]
    for gid in range(200):
        inh, info = SH.shuffled_writeback(th, k_, (900, 3, gid))
        ok_ms &= np.array_equal(np.sort(inh[:k_]), np.sort(th[:k_])) and \
            np.array_equal(np.sort(inh[k_:]), np.sort(th[k_:]))
        ok_sep &= bool(np.all(inh[:k_] > 0) and np.all(inh[k_:] < 0))
        ok_sep &= SH.shuffle_violation(th, inh, info) is None
check("parameter multiset preserved within each group; nothing moves between weights and biases",
      ok_ms and ok_sep, "5 group shapes x 200 keys")
rng_ = np.random.default_rng(1)
fixed, perm_ok = 0, True
for n in range(2, 13):
    for _ in range(1000):
        p = SH.derangement(n, rng_)
        fixed += int(np.sum(p == np.arange(n)))
        perm_ok &= sorted(p.tolist()) == list(range(n))
seen3 = {tuple(SH.derangement(3, rng_)) for _ in range(200)}
check("derangements: no fixed point for n = 2..12 (11,000 draws); n = 2 is the swap; both "
      "derangements of 3 occur", fixed == 0 and perm_ok and seen3 == {(1, 2, 0), (2, 0, 1)}
      and all(SH.derangement(2, rng_).tolist() == [1, 0] for _ in range(20)), f"{fixed} fixed points")
same_key = SH.shuffled_writeback(np.arange(8.0), 5, (900, 4, 77))
check("same (seed, generation, genome id) -> same shuffle; a different generation or id -> a different stream",
      np.array_equal(same_key[0], SH.shuffled_writeback(np.arange(8.0), 5, (900, 4, 77))[0])
      and len({tuple(SH.shuffled_writeback(np.arange(8.0), 5, (900, g_, i_))[1]["perm_weights"])
               for g_ in range(5) for i_ in range(5)}) > 1)
trivial = []
for k_, m_ in ((0, 0), (1, 0), (0, 1), (1, 1)):
    th = np.arange(1.0, k_ + m_ + 1)
    inh, info = SH.shuffled_writeback(th, k_, (900, 0, 0))
    trivial.append(np.array_equal(inh, th) and not info["nontrivial"] and info["positions_moved"] == 0
                   and SH.shuffle_violation(th, inh, info) is None)
inh, info = SH.shuffled_writeback(np.array([1.0, 2.0, 3.0]), 2, (900, 0, 0))
dead = random_genomes(xor, 1, seed=5, mutations=0)[0]
for c in dead.connections.values():
    c.enabled = False
net_dead = GenomeNetwork(dead, xor)
inh_d, info_d, _ = M.shuffled_inheritance(net_dead, dead, (900, 0, 0), X_fit, y_fit)
check("groups of 0 or 1 are left as they are and logged trivial; (2 weights, 1 bias) moves 2; "
      "a genome with no path to the output is a defined no-op",
      all(trivial) and info["nontrivial"] and info["positions_moved"] == 2 and inh.tolist() == [2.0, 1.0, 3.0]
      and net_dead.n_params == len(inh_d) and not info_d["nontrivial"],
      f"output unreachable: {net_dead.n_params} params, {info_d}")
inh, info = SH.shuffled_writeback(np.array([30.0, 30.0, 1.0]), 3, (900, 0, 1))
check("tied values: every position moves but values_changed counts only real changes",
      info["positions_moved"] == 3 and info["values_changed"] == 2, str(info["perm_weights"]))
state = (random.getstate(), np.random.get_state()[1].tobytes())
for gid in range(100):
    SH.shuffled_writeback(np.arange(10.0), 6, (900, 1, gid))
check("shuffling never reads or advances Python's random or numpy's global state",
      state == (random.getstate(), np.random.get_state()[1].tobytes()))

# neat-python's random stream and offspring are unchanged except through inherited values
def first_offspring(strategy, cfg_path):
    cfg = make_config(cfg_path)
    SP.configure(cfg, "adaptive", run_seed=900)
    pop = neat.Population(cfg, seed=900)
    e = M.Evolution(cfg, X_fit, y_fit, strategy=strategy, steps=200, quota=5,
                    budget=StepBudget(10**6), lr=0.1, keep_all=True, run_seed=900)
    np_before = np.random.get_state()[1].tobytes()
    st0 = random.getstate()
    e.evaluate(list(pop.population.items()), cfg)
    st1 = random.getstate()
    parents = {gid: copy.deepcopy(g) for gid, g in pop.population.items()}
    kids = pop.reproduction.reproduce(cfg, pop.species, cfg.pop_size, 0)
    refined = {s.genome_id for s in e.snapshots if s.steps}
    return dict(st=(st0 == st1, random.getstate()), np_same=np_before == np.random.get_state()[1].tobytes(),
                kids=kids, parents=parents, anc=dict(pop.reproduction.ancestors), refined=refined)


def structure(g):
    return (sorted((k, c.enabled) for k, c in g.connections.items()),
            sorted((k, n.activation, n.aggregation) for k, n in g.nodes.items()))


for label, cfg_path in (("real config", CONFIG),
                        ("value mutation off", config_with(weight_mutate_rate=0.0, weight_replace_rate=0.0,
                                                           bias_mutate_rate=0.0, bias_replace_rate=0.0))):
    L_, S_ = first_offspring("lamarck", cfg_path), first_offspring("shuffled", cfg_path)
    same_struct = list(L_["kids"]) == list(S_["kids"]) and all(
        structure(L_["kids"][k]) == structure(S_["kids"][k]) for k in L_["kids"])
    ok = (L_["st"][0] and S_["st"][0] and L_["st"][1] == S_["st"][1] and S_["np_same"]
          and same_struct and L_["anc"] == S_["anc"])
    detail = f"{len(S_['kids'])} offspring"
    if label == "value mutation off" and ok:
        unexplained, differing = 0, 0
        for k, kid_s in S_["kids"].items():
            kid_l = L_["kids"][k]
            par = [p for p in S_["anc"].get(k, ()) if p is not None and p in S_["parents"]]
            for ck, c in kid_s.connections.items():
                ws, wl = c.weight, kid_l.connections[ck].weight
                src = [p for p in par if ck in S_["parents"][p].connections
                       and S_["parents"][p].connections[ck].weight == ws
                       and L_["parents"][p].connections[ck].weight == wl]
                if not any(ck in S_["parents"][p].connections for p in par):
                    # add-node split: the new node -> output gene copies the split gene's weight
                    src = [p for p in par if any(S_["parents"][p].connections[q].weight == ws
                                                 and L_["parents"][p].connections[q].weight == wl
                                                 for q in S_["parents"][p].connections)]
                if ws != wl:
                    differing += 1
                    unexplained += not any(p in S_["refined"] for p in src)
                elif not src and par and any(ck in S_["parents"][p].connections for p in par):
                    unexplained += 1
        ok = unexplained == 0 and differing > 0
        detail += f"; {differing} inherited weights differ, all from a refined parent's gene ({unexplained} unexplained)"
    check(f"lamarck vs shuffled, first reproduction ({label}): same random state after evaluation and "
          "reproduction, numpy global state untouched, same parents, offspring ids and structure", ok, detail)

# full-budget run, determinism, artifacts
code_f, rd_f = run("--dataset", "spiral", "--inherit", "shuffled", *A2, "--run-id", "S_full")
code_f2, rd_f2 = run("--dataset", "spiral", "--inherit", "shuffled", *A2, "--run-id", "S_full2")
b = json.loads((rd_f / "budget.json").read_text())
ev_f = lines(rd_f)
check("shuffled a200x05 run: exit 0, spent == planned == per-generation == logged == 30,000",
      code_f == 0 and b["spent"] == b["planned"] == sum(b["per_generation"]) == b["logged_steps"]
      == sum(l["steps"] for l in ev_f) == 30000, b["summary"])
diff = same_artifacts(rd_f, rd_f2, drop_args=("run_id",))
check("two identical shuffled runs are byte-identical (run_meta aside)", code_f2 == 0 and not diff,
      f"differs: {diff}" if diff else "")
try:
    load_champion(rd_f)
    check("load_champion verifies the shuffled run's champion", True)
except ChampionMismatch as e:
    check("load_champion verifies the shuffled run's champion", False, str(e))
ref_l = [l for l in ev_f if l["refined"]]
moved = sum(l["shuffle"]["positions_moved"] for l in ref_l) / sum(len(l["theta_used_values"]) for l in ref_l)
check("shuffled run logs: theta_inherited == theta_post, every refined line has its shuffle, "
      "unrefined lines have none and keep theta_pre",
      all(l["theta_inherited"] == l["theta_post"] for l in ev_f)
      and all((l["shuffle"] is None) == (not l["refined"]) for l in ev_f)
      and all(l["theta_post"] == l["theta_pre"] for l in ev_f if not l["refined"]),
      f"{len(ref_l)} refined evaluations, {moved:.0%} of their parameters moved")
rows_f = list(csv.DictReader((rd_f / "speciation.csv").open()))
rows_st = list(csv.DictReader((arms[("static", "shuffled")][1] / "speciation.csv").open()))
comp_ok = all(abs(float(r["dist_mean"]) - sum(float(r[f"{c}_mean"]) for c in SP.COMPONENTS)) < 1e-9
              for r in rows_f + rows_st)
check("shuffled speciation logs: mean distance == sum of component means; adaptive <= 12 species; "
      "static threshold never changes", comp_ok and all(int(r["species"]) <= 12 for r in rows_f)
      and len({r["threshold"] for r in rows_st}) == 1, f"{len(rows_f)} + {len(rows_st)} rows")
cfg_d = make_config(CONFIG)
SP.configure(cfg_d, "adaptive", run_seed=901)
pop_d = neat.Population(cfg_d, seed=901)
e_d = M.Evolution(cfg_d, X_fit, y_fit, strategy="shuffled", steps=200, quota=5,
                  budget=StepBudget(10**6), lr=0.1, run_seed=901)
pop_d.run(e_d.evaluate, 4)
gl = list(pop_d.population.values())
errs = [abs(sum(SP.decompose(a, b_, cfg_d.genome_config).values()) - a.distance(b_, cfg_d.genome_config))
        for a in gl[:20] for b_ in gl[20:30]]
check("distance components sum to genome.distance on shuffled populations (200 pairs)",
      max(errs) < 1e-12, f"max error {max(errs):.1e}")

# fail-loud paths
def identity_shuffle(theta_used, k, key):
    inh, info = SH.shuffled_writeback(theta_used, k, key)
    n, m_ = info["n_weights"], info["n_biases"]
    info = {**info, "perm_weights": list(range(n)), "perm_biases": list(range(m_))}
    return np.asarray(theta_used, dtype=float).copy(), info


def cross_group(theta_used, k, key):
    inh, info = SH.shuffled_writeback(theta_used, k, key)
    if k and len(inh) > k:
        inh = inh.copy()
        inh[0], inh[k] = inh[k], inh[0]
    return inh, info


def unwritten(net, genome, key, X, y):
    theta_inh, info = SH.shuffled_writeback(net.get_params(), len(net.weights), key)
    return theta_inh, info, 0.0                         # never written into the genome


for label, target, broken in (("identity permutation", "shuffled_writeback", identity_shuffle),
                              ("weight swapped into a bias", "shuffled_writeback", cross_group),
                              ("shuffle not written back", "shuffled_inheritance", unwritten)):
    with patched(M, target, broken):
        code, rd = run("--dataset", "spiral", "--inherit", "shuffled", *A2, "--budget", "3000",
                       "--run-id", f"broken_shuffle_{target}_{broken.__name__}")
    fail = json.loads((rd / "failure.json").read_text()) if (rd / "failure.json").exists() else {}
    check(f"broken shuffle ({label}) is caught in-run: exit 6, failure.json, no champion",
          code == 6 and fail.get("exit_code") == 6 and not (rd / "champion.pkl").exists()
          and not (rd / "selection.json").exists(), fail.get("reason", f"exit {code}")[:90])
code, rd = run("--dataset", "spiral", "--inherit", "shuffled", *A2, "--speciation", "static",
               "--config", str(config_with(compatibility_threshold=0.3)), "--run-id", "S_static_crash")
fail = json.loads((rd / "failure.json").read_text()) if (rd / "failure.json").exists() else {}
b = json.loads((rd / "budget.json").read_text())
check("static species blow-up under shuffled: failure.json (exit 1, neat's spawn conflict), "
      "no champion, budget spent <= 30,000 and == logged",
      code == "raised RuntimeError" and fail.get("exit_code") == 1
      and "Configuration conflict" in fail.get("reason", "")
      and not any((rd / f).exists() for f in ("champion.pkl", "selection.json", "hall_of_fame.csv"))
      and b["spent"] <= 30000 and b["spent"] == b["logged_steps"] == sum(l["steps"] for l in lines(rd)),
      f"{fail.get('reason', '')[:60]}; spent {b['spent']}")
try:
    with contextlib.redirect_stderr(io.StringIO()):
        M.parse_args(["--inherit", "shuffled", "--steps", "0", "--generations", "5"])
    check("argparse rejects --inherit shuffled --steps 0", False)
except SystemExit as e:
    check("argparse rejects --inherit shuffled --steps 0", e.code == 2)
leaks = []
for f in rd_f.iterdir():
    if f.suffix == ".json" and f.name != "run_meta.json":
        leaks += [k for k in keys(json.loads(f.read_text())) if re.search("held|test", k, re.I)]
    if f.suffix == ".csv":
        leaks += [k for k in f.read_text().splitlines()[0].split(",") if re.search("held|test", k, re.I)]
leaks += [k for l in ev_f[:50] for k in keys(l) if re.search("held|test", k, re.I)]
check("shuffled run artifacts and log lines contain no held-out field; shuffle.py imports no data",
      not leaks and not re.search(r"^\s*(from|import)\s+(splits|datasets)\b",
                                  (HERE / "shuffle.py").read_text(), re.M), str(leaks))

print(f"\n{sum(results)}/{len(results)} checks passed — scratch dir {TMP}")
sys.exit(0 if all(results) else 1)
