#!/usr/bin/env bash
# Formal Q1 runs approved at Gate A: the fullK recipe with the fixed
# selection (commit 00425b2), NEAT seeds 3, 4, 5, 100M steps each.
# Champion = the run whose champion.pkl has the highest mean raw score on
# validation seeds 500,000,000..500,000,199. Held-out is not touched here.
set -uo pipefail
cd "$(dirname "$0")"
PY=../.venv/bin/python
RECIPE="--episodes 4 --w-track 0.2 --w-returns 0.1 --w-stall 0.2"

for seed in 3 4 5; do
  id=final_s$seed
  if [ -e "runs/$id" ]; then echo "$id exists — not touching it"; continue; fi
  $PY evolve.py $RECIPE --seed "$seed" --run-id "$id" > "runs/$id.log" 2>&1
  code=$?
  echo "== $id exit $code"; tail -5 "runs/$id.log"
  if [ $code -ne 0 ]; then echo "$id FAILED — no evaluation"; continue; fi
  $PY evaluate.py "runs/$id/champion.pkl" --split validation --episodes 200
  $PY analyze.py "runs/$id/champion.pkl" --episodes 50 > /dev/null
done
