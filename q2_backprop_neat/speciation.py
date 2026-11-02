"""Speciation for Q2: neat-python's native speciation, optionally with an
adaptive compatibility threshold chosen before each partition is committed.

    configure(config, mode="adaptive", band=(4, 12), step=1.2, bounds=(0.5, 100),
              run_seed=0)

Static mode is `DefaultSpeciesSet` unchanged, plus read-only logging.

Adaptive mode, at every speciation (generation 0, after every reproduce,
after an extinction reset):

  1. Dry-run the partition at the current threshold T. The dry run is a
     pure function of the real species set's representatives (in sorted
     species-id order), the population, the genome config and T, mirroring
     `DefaultSpeciesSet.speciate` line for line (same loops, same min()
     tie-breaking, same GenomeDistanceCache call order). It touches no
     random state, no species indexer, no Species object and no config.
  2. More than band[1] species: T *= step and dry-run again, until at most
     band[1]; if T is already at bounds[1], exit 9 (RunFailure).
     Fewer than band[0]: T /= step until at least band[0] or T reaches
     bounds[0]; a step that would give more than band[1] is undone (the
     previous T is kept, below the band) and the search stops.
  3. Set the config threshold to the chosen T and call the native
     `DefaultSpeciesSet.speciate` exactly once. Its species count must equal
     the dry run's, or the run stops (exit 10).

T persists between generations. Species keys, Species objects, dictionary
order, representatives and stagnation histories are neat-python's own.
Static mode runs the same single dry run at its fixed T, for logging and to
check the dry run against the native result on every generation.

Every speciation appends a row to `rows` (written to speciation.csv):
threshold, candidates tried, species counts, weight magnitudes, and the
distribution of compatibility distances over up to 500 genome pairs,
decomposed into neat-python's components. Pairs are drawn without
replacement from the sorted genome keys with
numpy.random.default_rng(SeedSequence([run_seed, generation])), so neat's
`random` is never touched. Nothing here reads data or accuracy.
"""

from __future__ import annotations

import neat
import numpy as np
from neat.species import GenomeDistanceCache


class SpeciationFailure(RuntimeError):
    def __init__(self, code: int, reason: str):
        super().__init__(reason)
        self.code = code


COMPONENTS = ("conn_weight", "conn_enabled", "conn_disjoint",
              "node_bias", "node_response_tc", "node_categorical", "node_disjoint")
N_PAIRS = 500


def dry_partition(species_set, population, config, threshold) -> list[list[int]]:
    """Member lists DefaultSpeciesSet.speciate would produce at `threshold`:
    existing species in sorted-sid order, then new species in creation order."""
    unspeciated = list(sorted(population.keys()))
    distances = GenomeDistanceCache(config.genome_config)
    new_representatives = {}
    new_members = {}
    for sid in sorted(species_set.species.keys()):
        s = species_set.species[sid]
        candidates = []
        for gid in unspeciated:
            g = population[gid]
            d = distances(s.representative, g)
            candidates.append((d, g))
        ignored_rdist, new_rep = min(candidates, key=lambda x: x[0])
        new_rid = new_rep.key
        new_representatives[sid] = new_rid
        new_members[sid] = [new_rid]
        unspeciated.remove(new_rid)

    new_index = 0
    while unspeciated:
        gid = unspeciated.pop(0)
        g = population[gid]
        candidates = []
        for sid, rid in new_representatives.items():
            rep = population[rid]
            d = distances(rep, g)
            if d < threshold:
                candidates.append((d, sid))
        if candidates:
            ignored_sdist, sid = min(candidates, key=lambda x: x[0])
            new_members[sid].append(gid)
        else:
            sid = ("new", new_index)          # a placeholder, never a real id
            new_index += 1
            new_representatives[sid] = gid
            new_members[sid] = [gid]
    return list(new_members.values())


def decompose(g0, g1, gc) -> dict[str, float]:
    """neat-python's g0.distance(g1, gc), split into components that sum to it
    (same iteration order as DefaultGenome.distance)."""
    out = dict.fromkeys(COMPONENTS, 0.0)
    cw, cd = gc.compatibility_weight_coefficient, gc.compatibility_disjoint_coefficient
    if g0.nodes or g1.nodes:
        disjoint = sum(1 for k in g1.nodes if k not in g0.nodes)
        bias = resp = cat = 0.0
        for k, n1 in g0.nodes.items():
            n2 = g1.nodes.get(k)
            if n2 is None:
                disjoint += 1
                continue
            bias += abs(n1.bias - n2.bias) * cw
            resp += (abs(n1.response - n2.response)
                     + abs(n1.time_constant - n2.time_constant)) * cw
            cat += ((n1.activation != n2.activation) + (n1.aggregation != n2.aggregation)) * cw
        m = max(len(g0.nodes), len(g1.nodes))
        out.update(node_bias=bias / m, node_response_tc=resp / m,
                   node_categorical=cat / m, node_disjoint=cd * disjoint / m)
    if g0.connections or g1.connections:
        disjoint = sum(1 for k in g1.connections if k not in g0.connections)
        weight = enabled = 0.0
        for k, c1 in g0.connections.items():
            c2 = g1.connections.get(k)
            if c2 is None:
                disjoint += 1
                continue
            weight += abs(c1.weight - c2.weight) * cw
            enabled += (c1.enabled != c2.enabled) * cw
        m = max(len(g0.connections), len(g1.connections))
        out.update(conn_weight=weight / m, conn_enabled=enabled / m,
                   conn_disjoint=cd * disjoint / m)
    return out


def sample_pairs(keys, run_seed, generation, n=N_PAIRS):
    keys = sorted(keys)
    i, j = np.triu_indices(len(keys), k=1)
    if len(i) > n:
        rng = np.random.default_rng(np.random.SeedSequence([run_seed, generation]))
        pick = np.sort(rng.choice(len(i), size=n, replace=False))
        i, j = i[pick], j[pick]
    return [(keys[a], keys[b]) for a, b in zip(i, j)]


class LoggedSpeciesSet(neat.DefaultSpeciesSet):
    """Native speciation; logs each partition (static mode)."""
    mode = "static"
    band = (4, 12)
    step = 1.2
    bounds = (0.5, 100.0)
    run_seed = 0
    current = None                 # the run's instance, so rows survive a failed init

    def __init__(self, config, reporters):
        super().__init__(config, reporters)
        # parameters are fixed per instance when the population is created
        self.band, self.step = LoggedSpeciesSet.band, LoggedSpeciesSet.step
        self.bounds, self.run_seed = LoggedSpeciesSet.bounds, LoggedSpeciesSet.run_seed
        self.rows: list[dict] = []
        self._calls = 0
        LoggedSpeciesSet.current = self

    def choose_threshold(self, config, population):
        t = self.species_set_config.compatibility_threshold
        return t, len(dry_partition(self, population, config, t)), 1, False

    def speciate(self, config, population, generation):
        start = self.species_set_config.compatibility_threshold
        continuing = len(self.species)
        t, predicted, tried, below = self.choose_threshold(config, population)
        self.species_set_config.compatibility_threshold = t
        super().speciate(config, population, generation)
        if len(self.species) != predicted:
            raise SpeciationFailure(10, f"dry run predicted {predicted} species at T={t}, "
                                        f"native speciation gave {len(self.species)}")
        self._calls += 1
        self._log(config, population, generation, start, t, tried, continuing, below)

    def _log(self, config, population, generation, start, t, tried, continuing, below):
        gc = config.genome_config
        w = np.array([abs(c.weight) for g in population.values()
                      for c in g.connections.values() if c.enabled] or [0.0])
        for_gen = generation if self._calls == 1 else generation + 1
        pairs = sample_pairs(population.keys(), self.run_seed, for_gen)
        comps = [decompose(population[a], population[b], gc) for a, b in pairs]
        totals = np.array([sum(c.values()) for c in comps]) if comps else np.zeros(1)
        to_rep = [population[gid].distance(s.representative, gc)
                  for s in self.species.values() for gid in s.members]
        row = {
            "generation": for_gen, "threshold_start": start,
            "threshold": t, "candidates_tried": tried, "species": len(self.species),
            "continuing": continuing, "new": len(self.species) - continuing,
            "below_band": below, "mean_abs_w": float(w.mean()), "max_abs_w": float(w.max()),
            "pairs": len(pairs), "dist_mean": float(totals.mean()),
            "dist_median": float(np.median(totals)), "dist_p90": float(np.quantile(totals, 0.9)),
        }
        for k in COMPONENTS:
            v = np.array([c[k] for c in comps]) if comps else np.zeros(1)
            row[f"{k}_mean"] = float(v.mean())
            row[f"{k}_median"] = float(np.median(v))
        row["to_rep_median"] = float(np.median(to_rep))
        self.rows.append(row)


class AdaptiveSpeciesSet(LoggedSpeciesSet):
    """Native speciation at a threshold chosen by dry runs (adaptive mode)."""
    mode = "adaptive"

    def choose_threshold(self, config, population):
        lo_n, hi_n = self.band
        t_min, t_max = self.bounds
        t = self.species_set_config.compatibility_threshold
        n = len(dry_partition(self, population, config, t))
        tried, below = 1, False
        if n > hi_n:
            while n > hi_n:
                if t >= t_max:
                    raise SpeciationFailure(9, f"{n} species at the threshold cap {t_max}; "
                                               f"band is {lo_n}-{hi_n}")
                t = min(t * self.step, t_max)
                n = len(dry_partition(self, population, config, t))
                tried += 1
        elif n < lo_n:
            while n < lo_n and t > t_min:
                t_next = max(t / self.step, t_min)
                n_next = len(dry_partition(self, population, config, t_next))
                tried += 1
                if n_next > hi_n:              # overshoot: keep the previous T
                    break
                t, n = t_next, n_next
            below = n < lo_n
        return t, n, tried, below


class SpeciesSafety(neat.reporting.BaseReporter):
    """Before reproduce: the committed partition must be reproducible."""

    def __init__(self, config, band_max):
        rc = config.reproduction_config
        self.min_size = max(rc.elitism, rc.min_species_size)
        self.pop_size = config.pop_size
        self.band_max = band_max

    def post_evaluate(self, config, population, species, best_genome):
        n = len(species.species)
        if not 1 <= n <= self.band_max or n * self.min_size > self.pop_size:
            raise SpeciationFailure(9, f"{n} committed species before reproduce: band max "
                                       f"{self.band_max}, safe limit "
                                       f"{self.pop_size // self.min_size}")


def safe_limit(config) -> int:
    rc = config.reproduction_config
    return config.pop_size // max(rc.elitism, rc.min_species_size)


def configure(config, mode="adaptive", band=(4, 12), step=1.2, bounds=(0.5, 100.0),
              run_seed=0):
    """Select the species-set type for a run and set its parameters."""
    cls = AdaptiveSpeciesSet if mode == "adaptive" else LoggedSpeciesSet
    LoggedSpeciesSet.band, LoggedSpeciesSet.step = tuple(band), float(step)
    LoggedSpeciesSet.bounds, LoggedSpeciesSet.run_seed = tuple(bounds), int(run_seed)
    LoggedSpeciesSet.current = None
    config.species_set_type = cls
    return cls
