# Q1 review demo — final_s5

- command: `python review_demo.py --run final_s5`
- git commit (now): `49b271b`; run trained at `bc5177dbae`
- champion: `runs/final_s5/champion.pkl`, sha256 `2bc37dd146b977b81d4e80e3bae4bf3d46b023b13aa8d9b4edd2b0058b9c0770`
- config: `runs/final_s5/neat_config.ini`, recipe: episodes 4, w_track 0.2, w_returns 0.1, w_stall 0.2, seed 5
- diagnostic seeds: 500000000..500000007 (items 2, 3, 6), 500000000..500000019 (item 7) — all from the validation range
- held-out seeds 1000000000..1000000099: compared in item 4, never played

## 1. Output -> action mapping

| outputs (fwd, back, jump) | action sent to env |
|---|---|
| [0.1, 0.1, 0.1] | [0, 0, 0] |
| [0.9, 0.1, 0.1] | [1, 0, 0] |
| [0.1, 0.9, 0.1] | [0, 1, 0] |
| [0.9, 0.9, 0.1] | [1, 1, 0] |
| [0.1, 0.1, 0.9] | [0, 0, 1] |
| [0.9, 0.1, 0.9] | [1, 0, 1] |
| [0.1, 0.9, 0.9] | [0, 1, 1] |
| [0.9, 0.9, 0.9] | [1, 1, 1] |
- `forward   x +12.00 ->  +6.17, max height 1.50`
- `backward  x +12.00 -> +17.83, max height 1.50`
- `jump      x +12.00 -> +12.00, max height 4.53`
- `none      x +12.00 -> +12.00, max height 1.50`

## 2. Determinism

- `seed 500000000: score +0, steps 3000, returns 23, touches 57`, identical on the second run: True
- `seed 500000001: score +0, steps 3000, returns 17, touches 57`, identical on the second run: True
- `seed 500000002: score -2, steps 3000, returns 23, touches 52`, identical on the second run: True

## 3. Sequential evaluator vs production evaluate.py

| seed | sequential (score, steps) | evaluate.py (score, steps) |
|---|---|---|
| 500000000 | (0.0, 3000) | (0.0, 3000) |
| 500000001 | (0.0, 3000) | (0.0, 3000) |
| 500000002 | (-2.0, 3000) | (-2.0, 3000) |
| 500000003 | (0.0, 3000) | (0.0, 3000) |
| 500000004 | (0.0, 3000) | (0.0, 3000) |
| 500000005 | (0.0, 3000) | (0.0, 3000) |
| 500000006 | (1.0, 3000) | (1.0, 3000) |
| 500000007 | (1.0, 3000) | (1.0, 3000) |

## 4. Seed disjointness (held-out compared, never played)

- `train        2036 seeds, range [50,000,000 .. 50,002,035]`
- `selection      40 seeds, range [450,000,000 .. 450,000,039]`
- `validation    200 seeds, range [500,000,000 .. 500,000,199]`
- `demo           20 seeds, range [500,000,000 .. 500,000,019]`
- `held-out      100 seeds, range [1,000,000,000 .. 1,000,000,099]`

## 5. Selection and budget audit (audit_run.py)

- PASS: run_meta.json: commit recorded, no tracked file modified — bc5177dbae, modified [], 9 untracked
- PASS: code and config identical to the recorded commit — evolve.py, episode.py, budget.py, slimevolley.py, neat_config.ini
- PASS: selection.json exists with status ok 
- PASS: no fallback / failure text in the run log — final_s5.log
- PASS: total environment steps <= 100,000,000 — 95,013,256
- PASS: every worker within its per-process cap — max 10,690,881 / 11,111,111 over 9 workers
- PASS: selection steps charged to the budget — log grew 2,345,604 after evolution, selection played 2,345,604
- PASS: hall_of_fame.csv: distinct candidates, as many as selection scored — 20 candidates
- PASS: champion.pkl sha256 = selection.json champion_sha256 — 2bc37dd146b9
- PASS: champion genome = top fresh-seed selection score — genome 24972, selection score -0.100
- PASS: train / selection / validation seeds pairwise disjoint — 2036 train, 40 selection, 200 validation
- PASS: no seed from the held-out range used anywhere 
- PASS: fitness_history has shaped and raw columns 
- PASS: validation eval: 200 raw-score episodes on validation seeds — mean +0.045
- PASS: validation json mean equals mean of its per-episode scores 

## 6. Champion replay and behaviour table

| seed | raw score | steps | returns | touches | longest possession || shaped: mean dist | shaped: stall steps |
|---|---|---|---|---|---||---|---|
| 500000000 | +0 | 3000 | 23 | 57 | 252 || 0.58 | 12 |
| 500000001 | +0 | 3000 | 17 | 57 | 239 || 0.53 | 0 |
| 500000002 | -2 | 3000 | 23 | 52 | 237 || 0.68 | 0 |
| 500000003 | +0 | 3000 | 24 | 56 | 169 || 0.57 | 0 |
| 500000004 | +0 | 3000 | 20 | 47 | 218 || 0.66 | 0 |
| 500000005 | +0 | 3000 | 24 | 53 | 179 || 0.56 | 0 |
| 500000006 | +1 | 3000 | 22 | 53 | 354 || 0.63 | 114 |
| 500000007 | +1 | 3000 | 21 | 58 | 334 || 0.64 | 94 |

GIF: `champion.gif` (seed 500000000), frames: `champion_frames.png`

## 7. Sanity check: champion vs random vs heuristic (20 validation seeds)

*Not a performance estimate: 20 seeds, and the champion was selected using validation seeds.*

| policy | mean raw score | mean steps | mean returns |
|---|---|---|---|
| random | -4.85 | 589 | 0.2 |
| heuristic (Tracker 0.05/0.7) | -4.05 | 2858 | 14.4 |
| champion | +0.20 | 3000 | 22.6 |

## 8. Selection failure mode, and tamper detection

- old total-only stop simulated: `evolve.py --run-id old_stop --budget 1500000 --workers 3 --episodes 2 --seed 7 --headroom-factor 0`

## Result

32/32 checks passed in 42 s.

## What this demo does not prove

- It does not estimate performance: items 3, 6 and 7 use 8-20 validation seeds,
  and the champion was chosen on validation. The reported number is the
  separate 100-episode held-out evaluation.
- It checks that evaluation, replay and selection agree with each other and
  with an independent re-implementation on a few seeds; it does not prove the
  environment's physics or the built-in opponent are what the assignment
  intended.
- Item 8 shows the *current* code fails loudly under the old stop rule; the
  full old-vs-new reproduction is `test_selection_budget.py` (case A).
- Behaviour descriptions in the report come from watching replays; this demo
  only checks the numbers behind them.
