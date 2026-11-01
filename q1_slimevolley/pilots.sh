#!/usr/bin/env bash
# Pilot study: which fitness signal learns at all? 15M steps per run,
# 2 NEAT seeds per arm, every champion scored on 200 *validation* episodes.
#
#   A  raw score, 1 game per genome (the shipped fitness, now seeded)
#   B  raw score, 4 games per genome
#   C  B + 0.05 per ball returned over the net
#   D  B + up to 1.0 for surviving the full 3000 steps
set -euo pipefail
cd "$(dirname "$0")"
PY=../.venv/bin/python
COMMON="--budget 15000000 --select-reserve 1500000"

run() {  # run <id> <seed> <args...>
  local id=$1 seed=$2; shift 2
  [ -f "runs/$id/champion.pkl" ] && return
  $PY evolve.py $COMMON --seed "$seed" --run-id "$id" "$@" > "runs/$id.log" 2>&1 \
    || { echo "$id failed (see runs/$id.log)"; return; }
  tail -3 "runs/$id.log" | head -2
  $PY evaluate.py "runs/$id/champion.pkl" --split validation --episodes 200 | head -2
}

mkdir -p runs
for seed in 1 2; do
  run pilotA_s$seed $seed --episodes 1
  run pilotB_s$seed $seed --episodes 4
  run pilotC_s$seed $seed --episodes 4 --w-returns 0.05
  run pilotD_s$seed $seed --episodes 4 --w-survival 1.0
done
