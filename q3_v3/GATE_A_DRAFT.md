# Q3 Gate A: proposal for approval (no formal run has started)

**Status: the experiment is complete. All five pairs ran (`54fdfbf`,
`0bd3e60`, `e2d82d4`, `63585b1`, `4ab2d6d`), and the final analysis is
committed (`0a2cc25`). The final result is the next section.** The earlier draft (`1189bae`, `b63deb0`) planned
Haiku against Sonnet 5; the Sonnet smoke changed that (see "Why not Sonnet").
The shipped client is not modified for Sonnet. Settled cost is unknown; every
$ is a local estimate at the `spend.py` rates.

## Final result (Gate A complete; primary COMPLETE)

**Completion.** All 10 of 10 planned runs completed: 5 of 5 in each arm.
There were no formal failures, so Amendment 1's failure handling was never
triggered.

**Primary: champion PUBLIC score, n = 5 per arm.**

| | median | mean | min | max | IQR |
|---|---|---|---|---|---|
| A (4 candidates) | −0.018213 | −0.017087 | −0.019444 | −0.012362 | 0.002220 |
| B (8 candidates) | −0.014905 | −0.015350 | −0.019945 | −0.013005 | 0.001897 |

- **Effect, B − A:** median +0.003307, mean +0.001737. Positive means B scored
  higher.
- **Exact permutation test** on the mean difference: p = 86/252 = 0.3413.
- **Bootstrap 95% CI** on the median difference: [−0.003033, +0.005813].
- **Fresh validation (seed 300)** agrees: B − A median +0.003549,
  p = 0.4048.
- **Verdict:** the difference does not survive the run-to-run spread at
  n = 5. The two arms overlap. The single best run is in A (A3, −0.012362)
  and the single worst is in B (B5, −0.019945). This means "not
  distinguishable at n = 5", not "no effect".
- **Cost:** B cost about 1.96× A per run ($0.7912 against $0.4045 mean).

**Checks.**
- The statistics were recomputed independently from the audit files, with
  `statistics` and exact fractions. They match `analyze_ab.py`.
- The identity check passed for all 10 runs.
- Every audit is PASS. Every run's tokens reconcile call for call. Nothing
  key-shaped appears in any artifact.

**Rejected responses: 4 of 720, all in arm B.** None affected a champion.
- Two were generated code comparing a complex number with `>` or `<`.
- Two were multi-block responses. The shipped `extract_code` used a one-line
  first block. The shipped loop is unchanged. Details are in
  `diagnostics/rejected_candidates_final/`.

## What the smokes established (all preserved and audited)

| run | model | tokens in / out | est $ | outcome |
|---|---|---|---|---|
| `smoke_haiku_g1c1_r3` | `anthropic/claude-haiku-4.5` | 1,209 / 1,098 | 0.0067 | one complete code block; candidate valid (−0.0448, worse than the seed's −0.0272); audit PASS |
| `smoke_sonnet5_g1c1` | `anthropic/claude-sonnet-5` | 1,375 / 2,048 | 0.0232 | output hit `MAX_TOKENS`; the visible text is 523 chars, cut mid-code; no closing fence, so valid 0/1; audit PASS (the champion is the seed) |

There are also three no-key failures with 0 calls: `smoke_haiku_g1c1`,
`smoke_haiku_g1c1_r2` and `mock_preflight_01`, the last being a mock run that
cost $0.

Estimated spend so far is **$0.0299**. Settled spend is unknown.

## Why not Sonnet as arm B

- **Observed.** All 2,048 output tokens were billed, but only about 150–200
  tokens of visible text came back, and they were cut off. One sample.
- **Proposed mechanism (unverified).** Hidden reasoning tokens count against
  `max_tokens`. The shipped client discards any reasoning field, so this
  cannot be checked from the logs.
- **Consequence 1.** At the shipped `MAX_TOKENS = 2048`, a Sonnet arm would
  mostly measure truncation, not optimisation.
- **Consequence 2.** The arm would cost about $1.34 a run if every call hits
  the cap. Five Sonnet runs plus five Haiku runs is about $8.8, which breaks
  the $2.90 reserve.
- **What would make it usable.** Raising `MAX_TOKENS` means editing the
  shipped `llm_client.py`, which needs Gate B and is a second change. Setting
  `EVO_REASONING` needs another smoke.
- **Kept for later.** The Sonnet observation is a candidate for the Q3
  finding. Any probe of it is optional, approved separately, and comes out of
  the probe budget.

## Question

At the shipped loop settings with Haiku 4.5, does doubling the candidates per
generation (4 → 8) change the final champion score by more than run-to-run
spread?

Doubling candidates also doubles tokens per run. So this compares breadth at
twice the cost; it is not an equal-cost comparison.

## Arms (frozen; identical except `--candidates`)

| arm | run IDs | model | generations | candidates | reasoning | cap |
|---|---|---|---|---|---|---|
| A, shipped default | `A_haiku_c4_r1` … `r5` | `anthropic/claude-haiku-4.5` (EVO_MODEL unset) | 12 | 4 | unset | 500,000 |
| B, one setting | `B_haiku_c8_r1` … `r5` | same | 12 | **8** | unset | 500,000 |

**Exact command.** Run it from `q3_v3/`, in your own terminal, with
`OPENROUTER_API_KEY` set. My shell has no key. For pair k:

```
bash formal_ab.sh k k
```

For each pair, `formal_ab.sh` runs these two lines, in this order:
```
../.venv/bin/python safe_run.py --client llm --generations 12 --candidates 4 --run-id A_haiku_c4_r<k>
../.venv/bin/python safe_run.py --client llm --generations 12 --candidates 8 --run-id B_haiku_c8_r<k>
```
It runs them with EVO_MODEL and EVO_REASONING unset.

After each run it does three things:
- runs `audit_run.py` with the key unset;
- runs `analyze_ab.py --check-run`, the 1.5× plan-stop;
- prints `spend_audit.py`.

It stops at the first non-zero exit and never retries. It keeps every run
and writes a log to `diagnostics/formal_batches/`.

**Run order.** A1 B1 A2 B2 … A5 B5. Each pair needs its own approval; this
request covers **pair 1 only**.

**Clean tree.** Launch from a clean, committed tree. `analyze_ab.py`
rejects any manifest whose `git_dirty` lists anything other than untracked
run, audit, batch-log or analysis output.

**Identity check.** `analyze_ab.py` compares every manifest field. Only these
may differ: `run_id`, `run_dir`, `candidates`, `command`, `started_utc`,
`spend_guard`, `git_dirty` (untracked output only) and `git_commit`.
Different commits are allowed only if they contain the same run code. The
check also verifies that the model, reasoning, generations, cap, shipped-file
hashes, versions and platform are equal, and that the command is exactly the
`safe_run.py` line above.

**No seed control.** Replicates are independent draws at the provider's
default sampling.

## Evidence (fixed now)

**Primary, descriptive:**
- All ten final champion scores on PUBLIC, each re-scored from `best.py` by
  `audit_run.py`.
- For each arm: median, mean, min–max and IQR.
- Between-arm effect: the difference in medians and the difference in means.
- Every run is reported, including failed and INVALID ones.

**Secondary:**
- Exact two-sided permutation test over all 252 splits of the ten runs. The
  smallest achievable p is 2/252 ≈ 0.008.
- A bootstrap 95% interval on the difference in medians.

**Exact definitions (fixed before `analyze_ab.py` was written):**
- **Scores.** Each run's score is the audit's re-score of `best.py` on PUBLIC.
  *(Superseded by Amendment 1 below:)* statistics use only runs whose audit
  verdict is PASS. Failed and INVALID runs are listed with their status and
  left out of the statistics.
- **Descriptive statistics.** Median, mean, min and max. Q1 and Q3 use
  `numpy.percentile` with the default linear method, the same as
  `statistics.quantiles(method="inclusive")`. IQR = Q3 − Q1.
- **Effect.** B − A, for both the median and the mean. Positive means arm B
  scored higher, which is better.
- **Permutation test.** The statistic is mean(B) − mean(A). Enumerate every
  way of relabelling the pooled scores into groups of the observed sizes.
  p = the fraction of relabellings with |statistic| ≥ |observed| − 1e-12.
  It is reported only when both arms have n ≥ 2.
- **Bootstrap.** Resample each arm independently with replacement, 10,000
  resamples, with `numpy.random.default_rng(20261102)` drawing index arrays of
  shape (10000, n). The interval is the 2.5th and 97.5th percentiles of
  median(B*) − median(A*). It is reported only when both arms have n ≥ 2.

Neither secondary test has to pass before a descriptive conclusion is allowed.

**Power.** n = 5 per arm detects only large separations. A null result means
"not distinguishable at n = 5".

**Also per run:**
- the champion's score on fresh validation (seed 300, n 512);
- estimated $ and tokens;
- the valid-candidate rate;
- the generation of the last improvement;
- whether the champion is still the seed.

**Ceiling.** The PUBLIC floor is about −0.0098, and the student reaches
−0.0096. If both arms reach it, the difference shows only in the secondary
measures.

**Invalid runs.** A champion that fails the static or interface audit marks
its run INVALID. The run is preserved and reported. No lower-ranked candidate
is substituted, and any replacement run needs approval.

### Amendment 1: failed runs (adopted after pair 1, before pair 2)

This was written after A1 and B1 were seen and before any later run. It
replaces the earlier rule, "Failed and INVALID runs are … left out of the
statistics". It also replaces the proposal in `PROGRESS.md` at `9906a41`.
The reason for it is that B1 used 80% of the shipped 500K per-run token
cap.

- **Run outcomes.** Every attempted formal run (one with a manifest) is
  either *completed* or a *formal failure*:
  - *completed* means `result.json` says success and the audit verdict is
    PASS;
  - a *formal failure* is anything else: `budget_exhausted`, `no_champion`,
    `error`, or an audit verdict of FAIL or INVALID_CHAMPION.

  A failure is an informative outcome of its arm, not a missing
  observation. It is preserved and reported. It is never rerun or replaced
  without approval.
- **Primary analysis.** The planned primary numeric comparison covers all
  ten champion scores.
  - **Complete:** all ten runs exist and all completed. Only then are the
    primary statistics computed.
  - **Incomplete:** any attempted run is a formal failure. The primary
    numeric comparison is then not computed. The analysis instead reports,
    per arm, the attempted, completed and failed counts, the completion and
    failure rates, and every failure's status.
  - **Pending:** runs are still missing and none has failed (interim only).
- **Secondary, labelled "survivor-conditioned".** The same statistics on
  completed runs only. It is always labelled as conditioned on survival.
  It is never presented as the primary result.
- **Exploratory sensitivity, labelled "exploratory".** For a failed run with
  at least one completed generation, take the best logged candidate at its
  last completed generation, the earliest at the logged best score. Re-score
  it on PUBLIC, but only if the static scan is clean. Then recompute the
  statistics with these values in place of the missing champions.
  - It is never a champion.
  - It is never written as `best.py`.
  - It is never used for selection or for any held-out step.

**Tooling.** The tooling is done and tested:
- `formal_ab.sh`;
- `analyze_ab.py` (identity check, per-run table, the statistics above);
- `test_ab.py`, 75/75 with mock fixtures only, including Amendment 1 (`fc771e8`).

## Budget (local estimates; settled cost unknown)

**Per-call basis**, from the Haiku smoke:
- generation 0 costs $0.0067 a call;
- later prompts carry three programs, about 3,300 input tokens measured on the
  smoke's own candidate.

| item | est / run | runs | est total | upper bound / run |
|---|---|---|---|---|
| spent so far (smokes) | | | 0.03 | |
| arm A, Haiku × 4 candidates | 0.42 | 5 | 2.11 | 0.88 |
| arm B, Haiku × 8 candidates | 0.84 | 5 | 4.21 | 1.75 |
| **formal total** | | | **6.32** | |
| optional finding probes (separately approved) | | | ≤ 0.75 | |
| failure/recovery reserve (not planned spend) | | | ≥ 2.90 | |

- **Hard guard (code).** `safe_run.py` refuses a run if the estimated spend
  so far plus that run's worst-case upper bound would go over $9.00. A run
  starts only when that sum is at or under $9.00. At the last B run the
  projection is about $5.5 + $1.75 = $7.25, which is under $9.00.
- **Plan stop.** After the first pair (A1 B1), recompute the per-run
  estimates. Stop and ask if:
  - the projected formal total exceeds $6.60;
  - any run costs more than 1.5× its estimate;
  - any run fails;
  - the provider reports insufficient credit.
- **Cheaper alternative for arm B.** `--candidates 2` costs about $0.21 a run,
  so the formal total would be about $3.16.

## Pair 1 (done)

| | A1 (4 candidates) | B1 (8 candidates) |
|---|---|---|
| estimated cost | $0.3719 | $0.8102 |
| tokens / share of the cap | 181,404 / 36% | 400,269 / 80% |
| PUBLIC / validation | −0.018818 / −0.019111 | −0.014905 / −0.015428 |
| audit | PASS | PASS |

Interim status: PENDING (`analysis/ab_interim_pair1_amend1/`). n = 1 per
arm, so no inference.

## Pair 2 (done)

| | A2 (4 candidates) | B2 (8 candidates) |
|---|---|---|
| estimated cost | $0.4113 | $0.8249 |
| tokens / share of the cap | 200,652 / 40% | 401,812 / 80.4% |
| PUBLIC / validation | −0.016598 / −0.016887 | −0.015395 / −0.015812 |
| audit | PASS | PASS |

Interim status: PENDING, with 4 of 4 runs completed
(`analysis/ab_interim_pair2/`).

## Pair 3 (done)

| | A3 (4 candidates) | B3 (8 candidates) |
|---|---|---|
| estimated cost | $0.4536 | $0.7767 |
| tokens / share of the cap | 222,023 / 44.4% | 380,943 / 76.2% |
| PUBLIC / validation | −0.012362 / −0.012220 | −0.013005 / −0.013074 |
| audit | PASS | PASS |

- **Spend guard, checked before the run (wording corrected).** Both sums were
  under the $9.00 guard:
  - before A3: $2.45 + $0.88 = $3.33;
  - before B3: about $2.84 + $1.75 = $4.59.

  The pair-3 text committed at `b6fdc51` wrote these as "≤ $9.00", which
  means the same thing but was easy to misread.
- **Interim status:** PENDING, with 6 of 6 runs completed
  (`analysis/ab_interim_pair3/`).

## Pair 4 (done)

| | A4 (4 candidates) | B4 (8 candidates) |
|---|---|---|
| estimated cost | $0.4209 | $0.7497 |
| tokens / share of the cap | 207,601 / 41.5% | 369,248 / 73.8% |
| PUBLIC / validation | −0.019444 / −0.019873 | −0.013498 / −0.013881 |
| audit | PASS | PASS |

- **Spend guard, checked before the run.** Before A4: $3.68 + $0.88 = $4.56.
  Before B4: about $4.10 + $1.75 = $5.85. Both were under the $9.00 guard.
- **Interim status:** PENDING, with 8 of 8 runs completed
  (`analysis/ab_interim_pair4/`).

## Pair 5 (done)

| | A5 (4 candidates) | B5 (8 candidates) |
|---|---|---|
| estimated cost | $0.3648 | $0.7942 |
| tokens / share of the cap | 180,065 / 36.0% | 392,648 / 78.5% |
| PUBLIC / validation | −0.018213 / −0.018977 | −0.019945 / −0.020520 |
| audit | PASS | PASS |

**Spend guard, checked before the run.** Before A5: $4.85 + $0.88 = $5.73.
Before B5: about $5.21 + $1.75 = $6.96. Both were under the $9.00 guard.

## Still unverified

- **The provider's current prices.** The local rates are estimates only.
- **Haiku's valid-candidate rate.** It is 1/1 from one call; the full runs
  measure it.
- **Whether later Haiku prompts truncate.** If outputs grow past 2,048 tokens,
  candidates are lost. `call_usage.jsonl` keeps every raw response, so this
  will be visible.

## Known risks

- Candidates run in-process with full privileges (shipped behaviour).
  `safe_run.py` removes the key from `os.environ` and the inherited
  environment. The key stays in the OpenAI client's memory and is still shown
  by macOS `ps -E`.
- If a call fails partway through a generation, `call_usage.jsonl` and
  `spend_audit.py` record and price the billed calls that the shipped
  `token_log.jsonl` misses.
- The shipped `spend.py` bills the mock run. `spend_audit.py` is the ledger.
