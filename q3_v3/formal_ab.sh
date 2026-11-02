#!/usr/bin/env bash
# Gate A formal runs: arm A (shipped default: Haiku, 4 candidates) and arm B
# (identical, 8 candidates), interleaved A_k then B_k for pairs FIRST..LAST.
#
#   bash formal_ab.sh 1 1      # only the first pair: A_haiku_c4_r1, B_haiku_c8_r1
#
# Run it in a shell where OPENROUTER_API_KEY is set. Each run goes through
# safe_run.py (fresh run ID, $9.00 spend guard, manifest/result, durable usage
# log). After each run: audit (with the key removed from its environment),
# the 1.5x plan-stop cost check, and the spend ledger.
#
# Stops at the FIRST non-zero exit (key missing, run ID exists, spend guard,
# provider error, budget exhaustion, missing champion, audit not PASS, plan
# stop) and never retries. Every run directory it created is kept.
#
# Test-only overrides (test_ab.py): Q3_CLIENT=mock, Q3_GENERATIONS (mock
# only), Q3_RUNS_DIR, Q3_AUDIT_DIR, Q3_LOG_DIR.
set -uo pipefail
cd "$(dirname "$0")"
PY="../.venv/bin/python"

FIRST="${1:-}"; LAST="${2:-}"
if ! [[ "$FIRST" =~ ^[1-5]$ && "$LAST" =~ ^[1-5]$ ]] || [ "$FIRST" -gt "$LAST" ]; then
  echo "usage: bash formal_ab.sh FIRST_PAIR LAST_PAIR   (1 <= FIRST <= LAST <= 5)"; exit 64
fi
CLIENT="${Q3_CLIENT:-llm}"
if [ "$CLIENT" = "llm" ]; then
  [ -n "${Q3_GENERATIONS:-}" ] && { echo "REFUSED: Q3_GENERATIONS is for mock tests only"; exit 64; }
  GEN=12
elif [ "$CLIENT" = "mock" ]; then
  GEN="${Q3_GENERATIONS:-12}"
else
  echo "REFUSED: Q3_CLIENT must be llm or mock"; exit 64
fi
RUNS_DIR="${Q3_RUNS_DIR:-runs}"
AUDIT_DIR="${Q3_AUDIT_DIR:-audits}"
LOG_DIR="${Q3_LOG_DIR:-diagnostics/formal_batches}"
unset EVO_MODEL EVO_REASONING           # both arms: shipped default model, no reasoning setting

if [ "$CLIENT" = "llm" ] && [ -z "${OPENROUTER_API_KEY:-}" ]; then
  echo "REFUSED: OPENROUTER_API_KEY is not set in this shell; nothing was started"; exit 10
fi

mkdir -p "$LOG_DIR"
LOG="$LOG_DIR/formal_ab_$(date -u +%Y%m%dT%H%M%SZ)_pairs${FIRST}-${LAST}_${CLIENT}.log"
[ -e "$LOG" ] && { echo "REFUSED: $LOG exists"; exit 1; }

main() {
  echo "formal_ab.sh pairs $FIRST..$LAST client=$CLIENT generations=$GEN runs_dir=$RUNS_DIR"
  echo "commit $(git rev-parse HEAD)"; git status --porcelain
  local k arm id cands rc extra=()
  [ -n "${Q3_RUNS_DIR:-}" ] && extra=(--runs-dir "$RUNS_DIR")
  for k in $(seq "$FIRST" "$LAST"); do
    for arm in A B; do
      if [ "$arm" = A ]; then id="A_haiku_c4_r$k"; cands=4; else id="B_haiku_c8_r$k"; cands=8; fi
      echo; echo "=== $id  (candidates $cands)  $(date -u +%FT%TZ)"
      $PY safe_run.py --client "$CLIENT" --generations "$GEN" --candidates "$cands" \
          --run-id "$id" "${extra[@]+"${extra[@]}"}"
      rc=$?
      [ $rc -ne 0 ] && { echo "STOPPED: $id exited $rc; no further runs attempted"; return $rc; }
      env -u OPENROUTER_API_KEY $PY audit_run.py "$RUNS_DIR/$id" --out-dir "$AUDIT_DIR"
      rc=$?
      [ $rc -ne 0 ] && { echo "STOPPED: audit of $id did not PASS; no further runs attempted"; return 20; }
      env -u OPENROUTER_API_KEY $PY analyze_ab.py --check-run "$RUNS_DIR/$id"
      rc=$?
      [ $rc -ne 0 ] && { echo "STOPPED: plan-stop check for $id exited $rc; no further runs attempted"; return 21; }
      env -u OPENROUTER_API_KEY $PY spend_audit.py --runs "$RUNS_DIR" | tail -4
    done
  done
  echo; echo "DONE: pairs $FIRST..$LAST completed; stop here for review"
}

main 2>&1 | tee "$LOG"
rc=${PIPESTATUS[0]}
echo "batch log: $LOG (exit $rc)"
exit "$rc"
