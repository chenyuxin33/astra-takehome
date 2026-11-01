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

# Possession clock for the anti-stalling penalty: steps the ball may stay on
# our half before each further step counts as stalling. Honest rally players
# peak around 300 steps; a juggler holds for thousands.
HOLD_LIMIT = 240


def action_from_outputs(outputs) -> list[int]:
    """Network outputs -> the env's MultiBinary(3) action."""
    return [1 if o > THRESHOLD else 0 for o in outputs]


def run_episode(net, env) -> dict:
    """Play one episode; return the score plus what happened along the way.

    Seeding is the caller's job (`env.seed(s)` before calling); this function
    only makes sure nothing carries over from a previous episode.

    Returns:
        score    total reward (points won minus points lost), in [-5, 5]
        steps    episode length; 3000 means it ran to the time limit
        returns  times the ball crossed from our half into the opponent's
        dist     mean horizontal |agent - ball| (world units) over the steps
                 the ball is on our half; 24 if it never was
        stall    steps the ball spent on our half beyond HOLD_LIMIT in a row
    """
    # env.reset() does not reset the built-in opponent's recurrent state, so
    # without this an episode's outcome depends on the episode before it.
    env.policy.reset()
    if hasattr(net, "reset"):
        net.reset()

    obs = env.reset()
    score, steps, returns, done = 0.0, 0, 0, False
    dist_sum, dist_n = 0.0, 0
    hold = stall = 0
    game = env.game
    ball_x = game.ball.x
    while not done:
        obs, reward, done, _ = env.step(action_from_outputs(net.activate(obs)))
        score += reward
        steps += 1
        # A point resets the ball to x=0, which would look like a crossing.
        if reward == 0 and ball_x > 0 >= game.ball.x:
            returns += 1
        ball_x = game.ball.x
        if ball_x > 0 and reward == 0:
            dist_sum += abs(game.agent_right.x - ball_x)
            dist_n += 1
            hold += 1
            stall += hold > HOLD_LIMIT
        else:
            hold = 0
    return {"score": score, "steps": steps, "returns": returns,
            "dist": dist_sum / dist_n if dist_n else 24.0, "stall": stall}


def play_episode(net, env) -> float:
    """Play one episode against the built-in opponent and return total reward."""
    return run_episode(net, env)["score"]
