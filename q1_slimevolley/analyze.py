"""Behavioural statistics for a genome: what does it actually do?

    python analyze.py runs/<run-id>/champion.pkl [--episodes 50]

Per episode, from the raw game state:
    ball_ours     fraction of in-play steps the ball is on our half
    longest_hold  longest stretch (steps) the ball stays on our half
    touches       ball-agent contacts (ball reverses vertical direction
                  within reach of us)
    touches_per_return   how many times we touch the ball before it
                  crosses: ~1 is a clean volley, >> 1 is juggling
    jump / fwd / back    fraction of steps each button is held
    at_net / at_wall     fraction of steps pinned against either end
    points_won / points_lost, and where the lost points landed

Uses validation seeds: this is for looking at behaviour, not for scoring.
"""

from __future__ import annotations

import argparse
import json
import statistics
from pathlib import Path

import slimevolley as sv
from episode import action_from_outputs
from evaluate import VALIDATION_BASE, config_for, load_config, load_genome
from evolve import make_net

NET_X = sv.REF_WALL_WIDTH / 2 + 1.5      # closest our agent can get to the net
WALL_X = sv.REF_W / 2 - 1.5              # farthest it can go


def episode_stats(net, seed: int) -> dict:
    env = sv.SlimeVolleyEnv()
    env.seed(seed)
    env.policy.reset()
    if hasattr(net, "reset"):
        net.reset()
    obs = env.reset()
    g = env.game
    me = g.agent_right
    s = {k: 0 for k in ("steps", "in_play", "ball_ours", "touches", "returns",
                        "jump", "fwd", "back", "at_net", "at_wall",
                        "points_won", "points_lost", "lost_deep", "lost_near_net")}
    hold = longest = 0
    prev_vy, prev_x = g.ball.vy, g.ball.x
    done = False
    while not done:
        act = action_from_outputs(net.activate(obs))
        obs, reward, done, _ = env.step(act)
        s["steps"] += 1
        s["fwd"] += act[0] and not act[1]
        s["back"] += act[1] and not act[0]
        s["jump"] += act[2]
        s["at_net"] += me.x <= NET_X + 0.05
        s["at_wall"] += me.x >= WALL_X - 0.05
        b = g.ball
        if reward > 0:
            s["points_won"] += 1
        elif reward < 0:
            s["points_lost"] += 1
            # where it landed, relative to us: behind us (deep) or in front
            if prev_x > me.x:
                s["lost_deep"] += 1
            else:
                s["lost_near_net"] += 1
        if reward != 0:
            hold = 0
            prev_vy, prev_x = b.vy, b.x
            continue
        s["in_play"] += 1
        if b.x > 0:
            s["ball_ours"] += 1
            hold += 1
            longest = max(longest, hold)
            near = (b.x - me.x) ** 2 + (b.y - me.y) ** 2 < (me.r + b.r + 0.6) ** 2
            if near and prev_vy < 0 <= b.vy:
                s["touches"] += 1
        else:
            if prev_x > 0:
                s["returns"] += 1
            hold = 0
        prev_vy, prev_x = b.vy, b.x
    n, ip = s["steps"], max(1, s["in_play"])
    return {
        "score": s["points_won"] - s["points_lost"], "steps": n,
        "points_won": s["points_won"], "points_lost": s["points_lost"],
        "lost_deep": s["lost_deep"], "lost_near_net": s["lost_near_net"],
        "ball_ours": s["ball_ours"] / ip, "longest_hold": longest,
        "touches": s["touches"], "returns": s["returns"],
        "touches_per_return": s["touches"] / max(1, s["returns"]),
        "jump": s["jump"] / n, "fwd": s["fwd"] / n, "back": s["back"] / n,
        "at_net": s["at_net"] / n, "at_wall": s["at_wall"] / n,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("genome")
    ap.add_argument("--episodes", type=int, default=50)
    ap.add_argument("--config", default=None)
    args = ap.parse_args()
    path = Path(args.genome)
    net = make_net(load_genome(path), load_config(args.config or config_for(path)))
    eps = [episode_stats(net, VALIDATION_BASE + i) for i in range(args.episodes)]
    summary = {k: statistics.mean(e[k] for e in eps) for k in eps[0]}
    summary["timeouts"] = sum(e["steps"] >= 3000 for e in eps)
    summary["max_longest_hold"] = max(e["longest_hold"] for e in eps)
    (path.parent / "behaviour.json").write_text(
        json.dumps({"summary": summary, "episodes": eps}, indent=1))
    for k, v in summary.items():
        print(f"  {k:20s} {v:9.3f}" if isinstance(v, float) else f"  {k:20s} {v:9d}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
