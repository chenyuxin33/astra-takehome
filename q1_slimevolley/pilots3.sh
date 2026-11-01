#!/usr/bin/env bash
# Pilot round 3. Rounds 1-2 learned nothing; an init scan found no genome in
# 1,600 random ones returning the ball >= 3 times per game, so sparse outcome
# signals (score, returns, survival) have nothing to select. Add a dense one:
# mean horizontal distance to the ball while it is on our half (random 7.5,
# tracker 0.6 world units).
#
#   H  4 games, -0.2 per unit of distance, +0.1 per return
#   I  4 games, -0.2 per unit of distance only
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
  run pilotH_s$seed $seed --episodes 4 --w-track 0.2 --w-returns 0.1
  run pilotI_s$seed $seed --episodes 4 --w-track 0.2
done
