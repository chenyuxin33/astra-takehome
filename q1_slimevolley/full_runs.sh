#!/usr/bin/env bash
# Full-budget runs (100M steps each), same NEAT seed, one difference:
#   fullJ  round-3 shaping: 4 games, -0.2/unit ball distance, +0.1/return
#   fullK  fullJ + possession clock: -0.2 per 100 steps the ball stays on our
#          half beyond 240 in a row (pilotI_s1 juggled to the time limit)
# Champions are compared on validation seeds; held-out is touched once, after.
set -euo pipefail
cd "$(dirname "$0")"
PY=../.venv/bin/python
SHAPING="--episodes 4 --w-track 0.2 --w-returns 0.1"
COMMON="--budget 100000000 --select-reserve 3500000 --seed 3"

run() {  # run <id> <args...>
  local id=$1; shift
  [ -f "runs/$id/champion.pkl" ] && return
  $PY evolve.py $COMMON --run-id "$id" "$@" > "runs/$id.log" 2>&1 \
    || { echo "$id failed (see runs/$id.log)"; return; }
  echo "== $id"; tail -4 "runs/$id.log"
  $PY evaluate.py "runs/$id/champion.pkl" --split validation --episodes 200
  $PY analyze.py "runs/$id/champion.pkl" --episodes 50 | grep -E "score|ball_ours|longest_hold |touches_per|returns|jump"
}

run fullJ $SHAPING
run fullK $SHAPING --w-stall 0.2
