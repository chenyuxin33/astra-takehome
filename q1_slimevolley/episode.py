"""The part you implement.

`evolve.py` handles the plumbing — population setup, parallel evaluation, step
accounting, writing results. This file is the piece it can't do for you.
"""

from __future__ import annotations

# The env presses a button whenever its value is > 0 (Agent.setAction), so raw
# sigmoid outputs (always > 0) would hold forward+backward+jump every step.
# Threshold at 0.5 instead: the midpoint of neat-python's sigmoid. Index order
# follows the env: [forward (toward the net), backward, jump].
THRESHOLD = 0.5


def action_from_outputs(outputs) -> list[int]:
    """Network outputs -> the env's MultiBinary(3) action."""
    return [1 if o > THRESHOLD else 0 for o in outputs]


def play_episode(net, env) -> float:
    """Play one episode against the built-in opponent and return total reward.

    Seeding is the caller's job (`env.seed(s)` before calling); this function
    only makes sure nothing carries over from a previous episode.
    """
    # env.reset() does not reset the built-in opponent's recurrent state, so
    # without this an episode's outcome depends on the episode before it.
    env.policy.reset()
    if hasattr(net, "reset"):
        net.reset()

    obs = env.reset()
    total, done = 0.0, False
    while not done:
        obs, reward, done, _ = env.step(action_from_outputs(net.activate(obs)))
        total += reward
    return total
