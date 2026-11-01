#!/usr/bin/env bash
# Q2 exploratory pilots (validation only; held-out is never read).
#
#   bash pilots.sh lr            # pilot 1: learning rate, 96 runs
#   bash pilots.sh lam <lr>      # pilot 2: penalty scale at the chosen lr, 60 runs
#   python pilot_summary.py lr | lam
#   DRY=1 bash pilots.sh lr      # print the exact commands, run nothing
#
# Pilot seeds 100-101 are disjoint from the formal seeds 0-4. Every run keeps
# its own directory under runs/ and its log runs/<id>.log, including failures.
# Runs go 9 at a time; a failed run does not stop the others, and the script
# exits non-zero if any run failed.
set -u
cd "$(dirname "$0")"
PY=../.venv/bin/python

mode="${1:-}"
jobs=()
case "$mode" in
  lr)
    for lr in 0.01 0.03 0.1 0.3; do
      for alloc in "10 1.0 a10x100" "200 0.05 a200x05"; do
        read -r steps frac tag <<< "$alloc"
        for strat in lamarck baldwin; do
          for ds in xor spiral spiral3; do
            for seed in 100 101; do
              id="pilot1_lr${lr}_${tag}_${strat}_${ds}_s${seed}"
              jobs+=("--dataset $ds --inherit $strat --steps $steps --refine-fraction $frac --lr $lr --seed $seed --run-id $id")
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
            id="pilot2_lam${lam}_a50x20_${strat}_${ds}_s${seed}"
            jobs+=("--dataset $ds --inherit $strat --steps 50 --refine-fraction 0.2 --lr $lr --lam $lam --seed $seed --run-id $id")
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

printf '%s\n' "${jobs[@]}" | xargs -P 9 -I{} sh -c \
  'id=$(echo "{}" | sed "s/.*--run-id //"); '"$PY"' main.py {} --quiet > runs/$id.log 2>&1 || echo "FAILED $id (exit $?)"' \
  | tee "runs/pilot_${mode}_failures.txt"
failed=$(wc -l < "runs/pilot_${mode}_failures.txt")
echo "${#jobs[@]} runs, $failed failed"
[ "$failed" -eq 0 ]
