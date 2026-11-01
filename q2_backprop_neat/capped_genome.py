"""A genome that never exceeds a cap on enabled connections.

Used for the small-network track (`main.py --max-conns 6`). Enforcing the cap
during reproduction means no over-cap network is ever created, refined or
charged, so all of the gradient budget goes to networks that can win.

    config = make_config("neat_config.ini", max_conns=6)

- add-connection does nothing when the genome is at the cap;
- add-node (net +1 enabled connection) does nothing at the cap;
- enable-toggles and crossover can still push the count over the cap (a
  matching gene can come enabled from the weaker parent), so after mutation
  and crossover a repair disables randomly chosen enabled connections until
  the count is at most the cap. It draws from the same global `random` that
  neat-python seeds, so runs stay deterministic. `repairs` counts how often
  it fired.
"""

from __future__ import annotations

import random

import neat


def enabled_count(genome) -> int:
    return sum(1 for c in genome.connections.values() if c.enabled)


class CappedGenome(neat.DefaultGenome):
    max_conns: int | None = None
    repairs = 0

    def mutate_add_connection(self, config):
        if self.max_conns is not None and enabled_count(self) >= self.max_conns:
            return
        super().mutate_add_connection(config)

    def mutate_add_node(self, config):
        if self.max_conns is not None and enabled_count(self) >= self.max_conns:
            return
        super().mutate_add_node(config)

    def mutate(self, config):
        super().mutate(config)
        self._repair()

    def configure_crossover(self, genome1, genome2, config):
        super().configure_crossover(genome1, genome2, config)
        self._repair()

    def _repair(self) -> None:
        if self.max_conns is None:
            return
        while enabled_count(self) > self.max_conns:
            key = random.choice(sorted(k for k, c in self.connections.items() if c.enabled))
            self.connections[key].enabled = False
            CappedGenome.repairs += 1


def make_config(path, max_conns: int | None = None) -> neat.Config:
    """A NEAT config; with a cap, genomes are CappedGenome.

    neat.Config reads the genome section named after the genome class, so the
    config is built with DefaultGenome (same [DefaultGenome] section, same
    genome config) and the type swapped afterwards; population creation and
    reproduction both construct genomes through config.genome_type.
    """
    config = neat.Config(neat.DefaultGenome, neat.DefaultReproduction,
                         neat.DefaultSpeciesSet, neat.DefaultStagnation, str(path))
    CappedGenome.max_conns, CappedGenome.repairs = max_conns, 0
    if max_conns is not None:
        config.genome_type = CappedGenome
    return config
