# Q1 — Slime volleyball with NEAT

**Result:** the champion `runs/final_s5/champion.pkl` scores **+0.050 mean raw score, 95% CI
[−0.150, +0.250]**. That's over 100 held-out-seed episodes, W/D/L 24/60/16.

- **T1–T3 are met:** the whole interval is above −1.0.
- **The mean is above 0 (the bonus line), but the interval contains 0.** So I don't claim the
  champion beats the built-in opponent. It plays it to a draw on average, mostly by long rallies
  that run out the 3000-step clock.

Every number below cites the file it comes from. All paths are relative to `q1_slimevolley/`.

**Time spent:** about 3 hours, against the 5–6 hours budgeted.

## Pipeline

| file | what it does |
|---|---|
| `episode.py` | `play_episode`. Three outputs, each > 0.5 presses forward / backward / jump. Resets the built-in opponent's RNN each episode, because `env.reset()` doesn't. `run_episode` also returns ball returns, distance to the ball and stall steps for shaping. |
| `evolve.py` | Every genome in a generation plays the same 4 seeded games. Fitness = score + 0.1·returns − 0.2·dist − 0.2·stall/100. The raw score is logged beside it. The champion is chosen by re-scoring the top 20 hall-of-fame genomes on 40 fresh seeds, charged to the budget. The run stops before any worker can hit its per-process cap, and fails loudly (no champion) if selection can't finish. |
| `evaluate.py` | Validation and held-out evaluation on disjoint seeds, with t and bootstrap CIs. |
| `audit_run.py`, `test_selection_budget.py`, `review_demo.py` | Acceptance audit, selection regression test, human-review demo. |
| `analyze.py`, `describe.py`, `plot_fitness.py`, `replay.py` | Behaviour statistics, architecture, curves, GIFs. |

**Seed ranges:** training seeds are seed·10M + gen·4 + i, selection seeds 400M+, validation
500M+, and held-out 1B+. The actual seeds used are saved in each run's `train_seeds.json`,
`selection.json` and `eval_*.json`.

**Reproduce the best run** (it ran from commit `bc5177d`; the stop generation depends on how
load splits across workers, so pin it):

```bash
cd q1_slimevolley
../.venv/bin/python evolve.py --episodes 4 --w-track 0.2 --w-returns 0.1 --w-stall 0.2 --seed 5 --run-id repro --generations 509
../.venv/bin/python evaluate.py runs/repro/champion.pkl --split heldout --episodes 100
```

## Fitness curve

![fitness curve](runs/final_s5/fitness_curve.png)

`runs/final_s5/fitness_curve.png`, plotted from `runs/final_s5/fitness_history.csv`. The top
panel is shaped fitness; the bottom is raw score. The two differ by about +2.3 at the end,
almost all of it from +0.1 per return × about 22 returns.

- **About 320 generations at random-play level, then an abrupt takeoff.** Once the dense
  distance term finds a genome that tracks the ball, rallies start and the raw score climbs
  from −4.8 to about 0 within roughly 100 generations.
  - The takeoff generation is the main thing the seed changes. With takeoff defined as the
    10-generation best raw score above −3, it was gen 200 for seed 3, 37 for seed 4 and 322 for
    seed 5.
- **A plateau near 0 raw score.** This is a ceiling set by the game, not a failure to converge.
  In validation, 199–200 of 200 games reach the 3000-step limit, so a champion that rallies
  without errors draws 0–0. Beating 0 requires actually winning points.
- **The population mean never leaves about −4.5.** With elitism 2 and these mutation rates,
  most offspring of a good genome lose the tracking behaviour. Only the best line improves.

**Spread across seeds** (`runs/final_s{3,4,5}/eval_validation.json`, 200 validation games each,
raw score):

| seed | validation mean | 95% CI |
|---|---|---|
| 3 | −0.205 | [−0.352, −0.058] |
| 4 | +0.015 | [−0.137, +0.167] |
| 5 | **+0.045** | [−0.085, +0.175] |

The champion was chosen by a rule fixed before the runs: highest validation mean. Seeds 4 and 5
are indistinguishable.

## Champion evaluation

| | value |
|---|---|
| mean raw score | **+0.050** |
| 95% CI (t / bootstrap) | [−0.150, +0.250] / [−0.150, +0.240] |
| episodes | 100, seeds 1,000,000,000–1,000,000,099 |
| W / D / L | 24 / 60 / 16 |
| episodes reaching the 3000-step limit | 99 / 100 |
| tier reached | T3. The bonus is met in the mean only; the CI includes 0. |

Source: `runs/final_s5/eval_heldout.json`, evaluated once (commit `4e9b51c`). The champion was
frozen before that; Gate C is recorded in the commit messages. Before that evaluation, no held-out seed appeared in any
artifact: the largest seed in all 66 run JSON files was 500,000,199.

## Champion architecture

Source: `runs/final_s5/architecture.json`, from `describe.py`.

- **The genome:** 18 nodes (12 in, 3 out, 3 hidden) and 14 connection genes, 10 of them enabled.
- **The part that affects actions:** 1 hidden node, 8 connections, 6 of 12 inputs.
- **Activations in use:** tanh on the forward and backward outputs, ReLU on the jump output and
  the hidden node. Two sigmoid hidden nodes exist but aren't on any input→output path.

What each output computes (neat-python's tanh is tanh(2.5z), so an output above 0.5 means
z > 0.22):

- **forward:** z = 8.40·x − 8.24·ball_x − 0.45·ball_vx − 0.82·opp_x − 0.12. Move toward the net
  when you're behind the ball. This is the hand-written tracker from `heuristic.py`, rediscovered.
- **backward:** z = 0.95 − 1.71·relu(0.31 − 9.91·ball_vx − 2.35·vy). Back off unless the ball
  is heading toward the net. Forward and backward pressed together cancel, so the agent stands.
- **jump:** relu(0.73 + 1.48·opp_vy) > 0.5. Jump unless the *opponent* is falling.

The network never reads the ball's height or vertical speed.

## Behavioural analysis

Sources:
- `runs/final_s5/behaviour.json`: `analyze.py`, 50 validation games;
- `review/final_s5_20261101_015401/`: GIF, frames and an 8-seed table from `review_demo.py`.

**What it does:**
- **It tracks the ball and bunts it back,** about 22.6 returns per game with 2.4 touches per
  return. The ball is on our side 61% of the time, and the longest possession averages 234
  steps (max 399). That's real back-and-forth: the frames show the ball crossing repeatedly.
- **It parks at the net 45% of the time** and almost never at the back wall (0.9%).
- **It holds jump 66% of the time,** timed off the opponent's vertical velocity rather than the
  ball.
- **It loses few points, and wins few.** Per game it wins 0.38 points and loses 0.26. Most lost
  points land between the agent and the net (0.20 per game) rather than behind it (0.06).

**Exploit-like aspects, stated plainly:**
1. **Its score is mostly clock management.** It doesn't out-play the opponent so much as
   outlast it: 60 of 100 held-out games end level (score 0) at the time limit.
2. **Its jump cue is the opponent's motion.** That is a correlate of this particular scripted
   opponent's rhythm, and I'd expect it not to transfer to another opponent. This is a
   hypothesis from the weights; I didn't test it.

**What the shaping did** (all in the pilots, `pilots*.sh`, and the full runs):
- **Distance term (`--w-track`):** without it nothing learned. 14 pilot runs, 15M steps each,
  ended at random level (validation −4.76 to −4.83). With it, 4 of 4 pilots reached −1.39 to −1.57.
- **It also produced a juggler.** `pilotI_s1` balances the ball on its head on its own side for
  an average of 2,300 consecutive steps, with 344 touches and 1.2 returns per game, until time
  runs out. See `media/pilotI_s1_juggler_frames.png`.
  - The raw score rewards this too: −1.48, the same as the honest pilots.
  - The **stall penalty** (`--w-stall`, steps over a 240-step possession) costs the juggler
    about −4 per game and an honest rally player about −0.1.
- **One paired comparison, with and without the stall penalty** (fullJ vs fullK, same seed):
  - The histories are identical until stalling first appears (about gen 200).
  - Validation: fullJ −1.11, fullK −0.275, with no juggling champion in either.
  - That is one pair, so it's suggestive only. Both champions also predate the selection fix;
    see the fourth item in the next section.

## What went wrong, and how I found it

1. **The shipped champion rule is a winner's curse.** The scaffold keeps the genome with the
   highest single-episode score ever seen.
   - My first champion "trained" to −2.00 but scored **−4.855** on 200 validation games, the
     same as random (`runs/smoke/eval_validation.json`).
   - **Fix:** common seeds within a generation, 4 games per genome, and re-scoring the hall of
     fame on fresh seeds. In `runs/final_s5/selection.json`, shaped training fitness for the 20
     candidates ranges 1.05–3.74, while their fresh-seed raw scores range −1.9 to −0.1.
2. **A flat fitness landscape: 14 runs learned nothing, and I tested whether that was a bug.**
   - Raw score, more games per genome, and heavy returns or survival bonuses all stayed at about
     −4.8 (`pilots.sh`, `pilots2.sh`).
   - Before tuning NEAT I checked the plumbing with a hand-written policy (`heuristic.py`).
     Ball-tracking moves raw score by only 0.1 (−4.87 → −4.75), less than the per-game noise
     (sd about 0.45), but quadruples returns.
   - A scan of 1,600 random generation-0 genomes found **none** returning the ball ≥ 3 times per
     game. So sparse signals had nothing to select.
   - **Fix:** a dense, graded signal, the distance to the ball, calibrated against reference
     policies before use (random 7.5, tracker 0.6 world units).
3. **Juggling exploit.** pilotI_s1 survived the full 3000 steps with only 1.2 returns per game,
   which shouldn't be possible.
   - `analyze.py` showed the ball on its own half 89% of the time; the frames confirmed
     head-balancing.
   - **Fix:** the possession-clock penalty above. Final selection still uses raw score only, so
     if stalling scored best, it would still be picked.
4. **My own selection fix silently fell back to the winner's curse.**
   - Both 100M runs (fullJ, fullK) had no `hall_of_fame.csv`. The log said the busiest worker
     "reached its share of the step budget during selection — falling back to the highest
     training fitness".
   - `budget.py` also caps each worker at budget/9, and load across workers is uneven (workers
     ended at 10.84–11.11M). Stopping on the *total* left the busiest worker no room for
     selection.
   - It had also hit 3 long-episode pilots unnoticed.
   - **Fix** (`00425b2`, `evolve.py` only):
     - stop when the busiest worker is within H = 2·(selection + one generation)/workers of its cap;
     - split selection into per-(candidate, seed) tasks;
     - replace every fallback with `selection.json` (failed) and a non-zero exit, with no champion written.
   - **Verification:** `test_selection_budget.py` (23/23) re-runs the old code to reproduce the
     bug, then shows the new code failing loudly under the old stop and succeeding otherwise. It
     checks budget, selection charging and champion identity independently.
   - fullJ and fullK are kept unchanged as evidence. Their champions aren't selection-validated.
5. **The opponent's RNN state leaked across episodes.** `env.reset()` doesn't reset
   `BaselinePolicy`. In `checks.py`, 10 of 200 episodes changed score depending on the episode
   before, which would make evaluation depend on order. Fixed in `play_episode`.
6. **Smaller bugs in my own tooling,** each caught by the check it was part of: a regex in the
   regression test that matched the wrong log line; a scoping bug that crashed the review demo;
   and an audit "clean tree" check too strict to pass for any run, because it counted the run's
   own untracked output. That check was narrowed to modified tracked files, plus a byte check
   that the code matches the recorded commit.

**Feedback on the scaffold:** the per-process cap (`budget // workers`) plus uneven worker load
means the usable budget is effectively about 94–95M. Any phase after evolution, such as
selection, has to plan around the busiest worker, not the total. The README's throughput
figure is also conservative: I measured 160k env steps/s per core, about 300k steps/s with 9
workers and NEAT nets.

## Anything surprising

- **Threshold outputs make weight scale irrelevant.** Scaling every initial weight and bias by
  0.3 gave identical generation-0 behaviour, to the decimal. A direct network acting on
  sign(w·obs + b) is scale-invariant, so the weight-scale parameters of NEAT's initialization
  do nothing here.
- **Final runs were reproducible across code changes.** `final_s3` reproduced `fullK`'s history
  row for row for all 426 shared generations, despite the selection rewrite in between.

## Human-review demo

```bash
cd q1_slimevolley && ../.venv/bin/python review_demo.py --run final_s5
```

32 checks, about 45 s, validation seeds only, and it never plays a held-out seed. Output goes to
`review/<run>_<time>/review_summary.md`, which also lists what the demo does *not* prove.
