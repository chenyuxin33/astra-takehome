#!/usr/bin/env bash
# Q2 exploratory pilots (validation only; no held-out metric is computed).
#
#   bash pilots.sh lr            # pilot 1b: learning rate, 96 runs
#   bash pilots.sh lam <lr>      # pilot 2b: penalty scale at the chosen lr, 60 runs
#   python pilot_summary.py lr | lam
#   DRY=1 bash pilots.sh lr      # print the exact commands, run nothing
#
# Runs use adaptive speciation and are named pilot1b_* / pilot2b_*. The
# static-threshold pilots (pilot1_*, pilot2_*, see runs/PILOTS.md) are kept
# as they are; this script cannot recreate their names.
#
# Pilot seeds 100-101 are disjoint from the formal seeds 0-4. Every run keeps
# its own directory under runs/ and its log runs/<id>.log, including failures.
# Runs go 9 at a time; a failed run does not stop the others, and the script
# exits non-zero if any run failed.
set -u
SELF="$(cd "$(dirname "$0")" && pwd)/$(basename "$0")"   # before cd: $0 may be relative
cd "$(dirname "$SELF")"
PY=../.venv/bin/python

mode="${1:-}"
if [ "$mode" = "__one" ]; then           # one job, called by xargs below
  shift
  id="${@: -1}"                          # the last argument (after --run-id)
  "$PY" main.py "$@" --quiet > "runs/$id.log" 2>&1
  code=$?
  [ "$code" -eq 0 ] || echo "FAILED $id (exit $code)"
  exit 0
fi
jobs=()
case "$mode" in
  lr)
    for lr in 0.01 0.03 0.1 0.3; do
      for alloc in "10 1.0 a10x100" "200 0.05 a200x05"; do
        read -r steps frac tag <<< "$alloc"
        for strat in lamarck baldwin; do
          for ds in xor spiral spiral3; do
            for seed in 100 101; do
              id="pilot1b_lr${lr}_${tag}_${strat}_${ds}_s${seed}"
              jobs+=("--dataset $ds --inherit $strat --steps $steps --refine-fraction $frac --lr $lr --seed $seed --speciation adaptive --run-id $id")
            done
          done
        done
      done
    done ;;
  lam)
    lr="${2:?usage: pilots.sh lam <lr>}"
    for lam in 0 0.001 0.004 0.016 0.064; do
      for strat in lamarck baldwin; do
        for ds in xor spiral spiral3; do
          for seed in 100 101; do
            id="pilot2b_lam${lam}_a50x20_${strat}_${ds}_s${seed}"
            jobs+=("--dataset $ds --inherit $strat --steps 50 --refine-fraction 0.2 --lr $lr --lam $lam --seed $seed --speciation adaptive --run-id $id")
          done
        done
      done
    done ;;
  *) echo "usage: pilots.sh lr | lam <lr>" >&2; exit 2 ;;
esac

if [ -n "${DRY:-}" ]; then
  printf "$PY main.py %s --quiet\n" "${jobs[@]}"
  echo "${#jobs[@]} runs"
  exit 0
fi
mkdir -p runs
for j in "${jobs[@]}"; do               # never overwrite a run or its log
  id="${j##*--run-id }"
  if [ -e "runs/$id" ] || [ -e "runs/$id.log" ]; then
    echo "runs/$id exists — refusing to start" >&2; exit 2
  fi
done

# Each job is one line of arguments; xargs -L 1 passes them to __one above.
# (xargs -I would cap a line at 255 bytes on macOS and run nothing.)
status="runs/${mode}_pilot_b_status_$(date +%Y%m%d_%H%M%S).txt"   # one per attempt
printf '%s\n' "${jobs[@]}" | xargs -P 9 -L 1 bash "$SELF" __one > "$status"
xargs_code=$?

# Do not trust the failure list alone: every expected run must have left
# either selection.json (success) or failure.json, and its log.
missing=0
for j in "${jobs[@]}"; do
  id="${j##*--run-id }"
  if ! { [ -f "runs/$id/selection.json" ] || [ -f "runs/$id/failure.json" ]; } \
     || [ ! -f "runs/$id.log" ]; then
    echo "NO RESULT $id" >> "$status"; missing=$((missing + 1))
  fi
done
failed=$(grep -c '^FAILED' "$status")
cat "$status"
echo "${#jobs[@]} runs: $failed failed, $missing without a result, xargs exit $xargs_code"
[ "$failed" -eq 0 ] && [ "$missing" -eq 0 ] && [ "$xargs_code" -eq 0 ]
