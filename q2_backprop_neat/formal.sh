#!/usr/bin/env bash
# Q2 formal runs (validation drives every choice; held-out is read only at Gate C).
#
#   bash formal.sh a1           # Gate A1: allocation study, 135 runs
#   bash formal.sh a3           # Gate A3: 150 positive-lambda frontier + 30 capped runs
#   bash formal.sh a2           # Gate A2: mechanism experiment, 180 runs (A2_PREREGISTRATION.md)
#   DRY=1 bash formal.sh a3     # print the exact commands, run nothing
#   python analyze_a1.py        # A1 tables + the pre-registered allocation rule
#   python analyze_a3.py        # frontier / <= 6 tables (+ --check-commands before running)
#
# A3 uses the A1-settled allocation a200x05 (200 steps x 5% x 30 generations).
# Its lambda = 0 frontier point is the 30 existing A1 a200x05 runs, whose
# commands differ from the frontier commands only in --lam (checked by
# analyze_a3.py --check-commands); they are not rerun.
#
# Fixed for every formal run: lr 0.1 (pilot 1b), adaptive speciation with
# the defaults (band 4-12, x/÷1.2, T in [0.5, 100]), formal seeds 0-4.
# A2 (confirmatory seeds 200-209, never used before) crosses
# {adaptive, static} speciation x {lamarck, baldwin, shuffled} at a200x05,
# lam 0. Static runs may crash in neat-python's reproduction; that is an
# outcome, never rerun. For a2 this script exits 0 when every run left a
# result (selection.json or failure.json, plus its log); analyze_a2.py
# --check-results then fails on any failure that is not an expected static
# crash.
# Every run keeps its directory and log under runs/, including failures;
# the script refuses to overwrite and exits non-zero unless every run left
# a result.
set -u
SELF="$(cd "$(dirname "$0")" && pwd)/$(basename "$0")"   # before cd: $0 may be relative
cd "$(dirname "$SELF")"
PY=../.venv/bin/python
LR=0.1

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
  a1)
    for ds in xor spiral spiral3; do
      for seed in 0 1 2 3 4; do
        jobs+=("--dataset $ds --inherit none --steps 0 --generations 30 --lr $LR --seed $seed --speciation adaptive --run-id a1_plain_g30_${ds}_s${seed}")
        for alloc in "10 1.0 a10x100" "50 1.0 a50x100" "50 0.2 a50x20" "200 0.05 a200x05"; do
          read -r steps frac tag <<< "$alloc"
          for strat in lamarck baldwin; do
            jobs+=("--dataset $ds --inherit $strat --steps $steps --refine-fraction $frac --lr $LR --seed $seed --speciation adaptive --run-id a1_${tag}_${strat}_${ds}_s${seed}")
          done
        done
      done
    done ;;
  a3)
    for ds in xor spiral spiral3; do
      for seed in 0 1 2 3 4; do
        for strat in lamarck baldwin; do
          for lam in 0.001 0.0028 0.008 0.023 0.064; do
            jobs+=("--dataset $ds --inherit $strat --steps 200 --refine-fraction 0.05 --lr $LR --lam $lam --seed $seed --speciation adaptive --run-id a3_lam${lam}_a200x05_${strat}_${ds}_s${seed}")
          done
          jobs+=("--dataset $ds --inherit $strat --steps 200 --refine-fraction 0.05 --lr $LR --max-conns 6 --seed $seed --speciation adaptive --run-id a3_cap6_a200x05_${strat}_${ds}_s${seed}")
        done
      done
    done ;;
  a2)
    for ds in xor spiral spiral3; do
      for seed in 200 201 202 203 204 205 206 207 208 209; do
        for reg in adaptive static; do
          tag=$([ "$reg" = adaptive ] && echo adapt || echo static)
          for strat in lamarck baldwin shuffled; do
            jobs+=("--dataset $ds --inherit $strat --steps 200 --refine-fraction 0.05 --lr $LR --seed $seed --speciation $reg --run-id a2_${tag}_${strat}_${ds}_s${seed}")
          done
        done
      done
    done ;;
  *) echo "usage: formal.sh a1 | a2 | a3" >&2; exit 2 ;;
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
status="runs/${mode}_formal_status_$(date +%Y%m%d_%H%M%S).txt"   # one per attempt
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
if [ "$mode" = a2 ]; then          # failures are classified by analyze_a2.py --check-results
  echo "next: ../.venv/bin/python analyze_a2.py --check-results"
  [ "$missing" -eq 0 ] && [ "$xargs_code" -eq 0 ]
else
  [ "$failed" -eq 0 ] && [ "$missing" -eq 0 ] && [ "$xargs_code" -eq 0 ]
fi
