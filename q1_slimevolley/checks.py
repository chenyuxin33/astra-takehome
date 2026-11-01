"""Sanity checks on the environment, run before trusting any training number.

    python checks.py

1. action semantics: which way does each button move the right-hand agent?
2. trivial policies: what do random / constant actions score? (the floor)
3. determinism: does env.seed(s) fully determine an episode?
4. opponent state: does the built-in RNN's state leak across env.reset()?
"""

from __future__ import annotations

import statistics
import time

import numpy as np

import slimevolley as sv
from episode import play_episode


class ConstNet:
    """Stands in for a NEAT net: always emits the same outputs."""

    def __init__(self, outputs):
        self.outputs = outputs

    def activate(self, obs):
        return self.outputs


class RandomNet:
    def __init__(self, seed):
        self.rng = np.random.default_rng(seed)

    def activate(self, obs):
        return self.rng.random(3)


def check_actions():
    print("1. action semantics (right agent starts at x=+12, net at x=0)")
    for name, act in [("forward", [1, 0, 0]), ("backward", [0, 1, 0]),
                      ("jump", [0, 0, 1]), ("none", [0, 0, 0])]:
        env = sv.SlimeVolleyEnv()
        env.seed(0)
        env.reset()
        a = env.game.agent_right
        x0, ymax = a.x, a.y
        for _ in range(10):
            env.step(act)
            ymax = max(ymax, a.y)
        print(f"   {name:9s} x {x0:+6.2f} -> {a.x:+6.2f}   max y {ymax:5.2f}")


def score(net_factory, seeds, reset_opponent=True):
    out = []
    for s in seeds:
        env = sv.SlimeVolleyEnv()
        env.seed(s)
        out.append(play_episode(net_factory(s), env))
    return out


def check_trivial(n=100):
    print(f"\n2. trivial policies, {n} seeds each (mean, sd)")
    seeds = range(n)
    policies = {
        "random": lambda s: RandomNet(s),
        "do nothing": lambda s: ConstNet([0, 0, 0]),
        "always jump": lambda s: ConstNet([0, 0, 1]),
        "hug net": lambda s: ConstNet([1, 0, 0]),
        "hug net+jump": lambda s: ConstNet([1, 0, 1]),
        "hug back wall": lambda s: ConstNet([0, 1, 0]),
    }
    for name, f in policies.items():
        r = score(f, seeds)
        print(f"   {name:14s} {statistics.mean(r):+.2f}  {statistics.stdev(r):.2f}")


def check_determinism():
    print("\n3. determinism: same seed, fresh env each time")
    a = score(lambda s: RandomNet(s), range(20))
    b = score(lambda s: RandomNet(s), range(20))
    print(f"   identical: {a == b}")


def check_opponent_leak(n=200):
    print("\n4. opponent RNN state across env.reset() (one env reused)")
    env = sv.SlimeVolleyEnv()
    leaked, clean = [], []
    for s in range(n):
        # leaked: replicate play_episode minus the policy reset
        env.seed(s)
        obs, total, done = env.reset(), 0.0, False
        while not done:
            obs, r, done, _ = env.step([0, 0, 1])
            total += r
        leaked.append(total)
        env.seed(s)
        clean.append(play_episode(ConstNet([0, 0, 1]), env))
    diff = sum(x != y for x, y in zip(leaked, clean))
    print(f"   episodes whose score changes with the reset: {diff}/{n}")
    print(f"   mean without reset {statistics.mean(leaked):+.3f}, "
          f"with reset {statistics.mean(clean):+.3f}")


def check_speed():
    print("\n5. throughput (one core)")
    env = sv.SlimeVolleyEnv()
    env.seed(0)
    env.reset()
    t, n = time.perf_counter(), 30_000
    for _ in range(n):
        _, _, done, _ = env.step([0, 0, 1])
        if done:
            env.reset()
    print(f"   env only: {n / (time.perf_counter() - t):,.0f} steps/s")


if __name__ == "__main__":
    check_actions()
    check_trivial()
    check_determinism()
    check_opponent_leak()
    check_speed()
