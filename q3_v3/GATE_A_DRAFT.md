# Q3 Gate A: proposal for approval (no formal run has started)

**Status: proposed, not approved.** The earlier draft (git history, `1189bae`
and `b63deb0`) planned Haiku against Sonnet 5. The paid smokes changed that:
Sonnet 5 at the shipped settings can't be used as arm B (see "Why not Sonnet").
Every paid run needs explicit approval first (CLAUDE.md §5). Settled cost is
unknown; every $ below is a local estimate at the `spend.py` rates.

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

## Arms (identical except `--candidates`)

| arm | runs | command (from `q3_v3/`, in a shell that holds the key) |
|---|---|---|
| A, shipped default | 5 | `env -u EVO_MODEL -u EVO_REASONING ../.venv/bin/python safe_run.py --client llm --run-id A_haiku_c4_r<k>` |
| B, one setting | 5 | `env -u EVO_MODEL -u EVO_REASONING ../.venv/bin/python safe_run.py --client llm --candidates 8 --run-id B_haiku_c8_r<k>` |

**Shared settings:** model `anthropic/claude-haiku-4.5`; 12 generations; cap
500,000 tokens; no reasoning setting.

**Order.** Interleaved: A1 B1 A2 B2 … A5 B5. Proposed delivery is
`formal_ab.sh`, a free script to write after approval. You run it in your
terminal. It:
- calls `safe_run.py` for each run in that order;
- stops at the first non-zero exit, whether from the spend guard, a provider
  error or a missing champion;
- never retries.

After each run, or after the batch, I run `audit_run.py` and `spend_audit.py`
with `env -u OPENROUTER_API_KEY`.

**Identity check.** `analyze_ab.py` compares every `manifest.json` by script.
The manifests must differ only in `run_id`, `run_dir`, `candidates`,
`command`, times and `spend_guard`. Commit, model, reasoning and shipped-file
hashes must be equal. The script fails loudly otherwise.

**No seed control.** The client sets no temperature or seed, so replicates are
independent draws at the provider's defaults.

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
  Statistics use only runs whose audit verdict is PASS. Failed and INVALID
  runs are listed with their status and left out of the statistics.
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

**Free steps before the first formal run, needing no further approval:**
- `analyze_ab.py`, which does the identity check, the statistics, validation
  scores and the per-run table, tested on mock runs in a temporary directory;
- `formal_ab.sh`.

Both are committed before any formal run.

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

- **Hard guard (code).** Estimated spend plus the next run's upper bound must
  stay ≤ $9.00. At the last B run, the projection is about $5.5 + $1.75.
- **Plan stop.** After the first pair (A1 B1), recompute the per-run
  estimates. Stop and ask if:
  - the projected formal total exceeds $6.60;
  - any run costs more than 1.5× its estimate;
  - any run fails;
  - the provider reports insufficient credit.
- **Cheaper alternative for arm B.** `--candidates 2` costs about $0.21 a run,
  so the formal total would be about $3.16.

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
