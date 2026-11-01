"""Hand-written policies, run through the same run_episode() as training.

    python heuristic.py

Diagnostic for "is the task learnable through this wiring, and what signal
does fitness see?" A ball-tracking policy that never jumps barely moves the
score (-4.75 vs -4.87 random) but quadruples ball returns, which is why raw
score alone gave evolution nothing to climb.
"""

from __future__ import annotations

import statistics

import slimevolley as sv
from episode import run_episode
from evaluate import VALIDATION_BASE


class Tracker:
    """Stand `offset` behind the ball; jump when it is near and below `jump_h`.

    Observations are in our own frame, in units of 10: x > 0 is our half and
    larger x is farther from the net.
    """

    def __init__(self, offset: float, jump_h: float):
        self.offset, self.jump_h = offset, jump_h

    def activate(self, o):
        x, _, _, _, bx, by, _, _ = o[:8]
        target = bx + self.offset
        fwd = 1.0 if target < x - 0.02 else 0.0
        back = 1.0 if target > x + 0.02 else 0.0
        jump = 1.0 if (abs(bx - x) < 0.3 and by < self.jump_h and bx > 0) else 0.0
        return [fwd, back, jump]


def main(n: int = 60) -> None:
    print(f"{n} validation seeds each")
    for off in (0.0, 0.05, 0.1, 0.2):
        for jh in (0.0, 0.4, 0.7):
            res = []
            for s in range(n):
                env = sv.SlimeVolleyEnv()
                env.seed(VALIDATION_BASE + s)
                res.append(run_episode(Tracker(off, jh), env))
            sc = [r["score"] for r in res]
            print(f"offset {off:.2f} jump_h {jh:.1f}: score {statistics.mean(sc):+.2f}"
                  f"  steps {statistics.mean(r['steps'] for r in res):5.0f}"
                  f"  returns {statistics.mean(r['returns'] for r in res):5.1f}")


if __name__ == "__main__":
    main()
