#!/usr/bin/env bash
# Mock preflight: the shipped optimizer with the offline mock client, through
# safe_run.py, then every check we need before a paid run. No network.
#
#   bash mock_preflight.sh <run-id> <output-dir>
#   e.g. bash mock_preflight.sh mock_preflight_01 diagnostics/mock_preflight_01
#
# Exits non-zero at the first failed expectation. Mock scores mean nothing
# about optimizer performance: the mock client samples a fixed canned pool.
set -euo pipefail
cd "$(dirname "$0")"
PY="../.venv/bin/python"
RUN_ID="${1:?run id}"
OUT="${2:?output dir}"
[ -e "$OUT" ] && { echo "refusing to overwrite $OUT"; exit 1; }
mkdir -p "$OUT/race"

step() { printf '\n=== %s\n' "$1"; }
unset OPENROUTER_API_KEY EVO_MODEL EVO_REASONING   # mock needs none of them

step "commit / dirty state"
git rev-parse HEAD; git status --porcelain

step "1. mock run through safe_run.py (shipped loop, defaults: 12 generations x 4 candidates)"
$PY safe_run.py --client mock --run-id "$RUN_ID"

step "2. run audit"
$PY audit_run.py "runs/$RUN_ID"

step "3. reuse of the run ID must be refused (expect exit 2)"
set +e; $PY safe_run.py --client mock --run-id "$RUN_ID"; rc=$?; set -e
[ "$rc" -eq 2 ] || { echo "expected exit 2, got $rc"; exit 1; }
echo "refused with exit $rc, as expected"

step "4. spend: model-aware audit (mock = \$0) vs shipped spend.py"
$PY spend_audit.py
echo "--- shipped spend.py (prices mock tokens at Haiku rates: a known scaffold defect)"
$PY spend.py || true

step "5. malformed output, planted rule-breakers, invariant failures (test suites)"
$PY test_q3.py
$PY test_student.py

step "6. race.py on PUBLIC with the mock champion (plumbing only; plots in $OUT/race)"
( cd "$OUT/race" && "../../../$PY" ../../../race.py "../../../runs/$RUN_ID/best.py" )

step "7. frozen files"
git status --porcelain -- ../q1_slimevolley ../q2_backprop_neat evo spend.py tasks data.py \
    baselines.py vae.py race.py baseline_cache
[ -z "$(git status --porcelain -- ../q1_slimevolley ../q2_backprop_neat evo spend.py tasks \
    data.py baselines.py vae.py race.py baseline_cache)" ] && echo "unchanged"

step "preflight complete"
