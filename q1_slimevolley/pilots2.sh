#!/usr/bin/env bash
# Pilot round 2. Round 1 (pilots.sh) learned nothing in any arm; heuristic.py
# showed why: ball-tracking moves raw score by ~0.1 (inside the noise) but
# returns 0.7 -> 2.8 -> 10 and steps 600 -> 1400 -> 2500. So: shaping weights
# big enough to dominate per-episode score noise (sd ~0.45).
#
#   E  4 games, +0.3 per return
#   F  4 games, +1.0 per return     (returns dominate score)
#   G  4 games, +3.0 for surviving to the 3000-step limit
set -euo pipefail
cd "$(dirname "$0")"
PY=../.venv/bin/python
COMMON="--budget 15000000 --select-reserve 1500000"

run() {  # run <id> <seed> <args...>
  local id=$1 seed=$2; shift 2
  [ -f "runs/$id/champion.pkl" ] && return
  $PY evolve.py $COMMON --seed "$seed" --run-id "$id" "$@" > "runs/$id.log" 2>&1 \
    || { echo "$id failed (see runs/$id.log)"; return; }
  echo "== $id"; tail -3 "runs/$id.log" | head -2
  $PY evaluate.py "runs/$id/champion.pkl" --split validation --episodes 200 | sed -n '1p;4p'
}

mkdir -p runs
for seed in 1 2; do
  run pilotE_s$seed $seed --episodes 4 --w-returns 0.3
  run pilotF_s$seed $seed --episodes 4 --w-returns 1.0
  run pilotG_s$seed $seed --episodes 4 --w-survival 3.0
done
