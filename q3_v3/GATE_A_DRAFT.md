# Q3 Gate A — DRAFT pre-registration (not approved; nothing paid has run)

Status: **draft**. Arm B is **not frozen** until a paid Sonnet smoke confirms
the exact slug, availability, output behaviour and actual cost. Every paid
call, smokes included, needs explicit approval first (CLAUDE.md §5).

## Question

At the shipped loop settings, does the optimizer model (Haiku 4.5 vs Sonnet 5)
change the final champion score by more than run-to-run spread?

## Arms (identical except the model)

| arm | runs | command (from `q3_v3/`) |
|---|---|---|
| A, shipped default | 5 | `../.venv/bin/python safe_run.py --client llm --run-id A_haiku_r<k>` (EVO_MODEL unset, so `anthropic/claude-haiku-4.5`) |
| B, model only | 5 | `EVO_MODEL=<slug confirmed by smoke> ../.venv/bin/python safe_run.py --client llm --run-id B_sonnet_r<k>` |

- **Settings:** 12 generations × 4 candidates; cap 500,000 tokens;
  EVO_REASONING unset for both arms.
- **Order:** interleaved, A1 B1 A2 B2 … A5 B5. Each run is followed by
  `audit_run.py runs/<id>` and `spend_audit.py`.
- **Identity check:** the two arms' `manifest.json` files are compared by a
  script. They must differ only in `model`, `run_id`, `run_dir`, times,
  `command` and `spend_guard`. Shipped-file hashes and commit must be equal.
- **No seed control:** `llm_client` sets no temperature or seed, so replicates
  are independent draws at the provider's defaults.

## Evidence (fixed now)

**Primary, descriptive:**
- All ten final champion scores on PUBLIC, each re-scored from `best.py` by
  `audit_run.py`.
- For each arm: median, mean, min–max and IQR.
- Between-arm effect: the difference in medians and the difference in means.
- Every run is reported, including failed and invalid ones.

**Secondary:**
- Exact two-sided permutation test over all 252 ways to split the ten runs.
  The smallest achievable p is 2/252 ≈ 0.008.
- A bootstrap 95% interval on the difference in medians.

Neither secondary test has to pass before a descriptive conclusion is allowed.

**Power.** With 5 runs per arm, only a large separation shows up as more than
spread. A null result means "not distinguishable at n = 5", not "no effect".

**Also reported for every run:**
- the champion's score on fresh validation (seed 300, n 512);
- local estimated $ and tokens;
- the valid-candidate rate;
- the generation of the last improvement;
- whether the champion is still the seed program.

**Ceiling risk.** The student reaches −0.0096 on PUBLIC and the PUBLIC floor
is about −0.0098. If champions cluster near it, model differences may only
show in the secondary measures.

**Invalid runs.** A champion that fails the static or interface audit marks
its run INVALID. The run is preserved and reported. No lower-ranked candidate
is substituted, and any replacement run needs approval.

## Budget (provisional; local estimates at `spend.py` rates)

| item | estimate | ceiling |
|---|---|---|
| Haiku smoke (1 generation × 1 candidate) | ≈ $0.005 | $0.018 (`run_upper_bound`) |
| Sonnet smoke (1 × 1) | ≈ $0.01 | $0.037 |
| Arm A, 5 × ≈ $0.40 | ≈ $2.00 | |
| Arm B, 5 × ≈ $0.80 | ≈ $4.00 | |
| optional finding probes (each approved separately) | | $0.75–1.00 |
| failure/recovery reserve, never planned | ≥ $2.90 | |

**Hard guard (in code).** `safe_run.py` refuses an llm run when estimated
spend so far plus that run's upper bound would exceed **$9.00**. The upper
bound is $0.88 for a Haiku run and $1.75 for a Sonnet run.

**Plan-level stop.** Return to the user if any run costs more than 1.5× its
estimate, if a provider error occurs, or if the formal estimate would cut
into the $2.90 reserve.

## Still unverified before the first paid call

- **Current OpenRouter prices** for `anthropic/claude-haiku-4.5` and Sonnet 5.
  The `spend.py` table is not proof of them.
- **Whether the usage fields match billing.** This cannot be checked. ASTRA
  provisioned the key without a dashboard the user can see, so settled cost
  stays unknown. All $ figures are estimates from the `spend.py` rates, and
  the $9.00 guard with worst-case upper bounds is what keeps spend in check.
- **Whether the client works end to end.** The openai 3.42.0 client must reach
  OpenRouter at `BASE_URL` and return text with a fenced code block that the
  loop extracts.
- **The exact Sonnet 5 slug, and how it behaves at MAX_TOKENS = 2048**
  (truncated code blocks).
- **That the key is set in the shell running the command.** That is the
  user's step; this session does not read the key.

## Known risks

- Loop candidates run in-process with full privileges and the key in the
  environment (shipped behaviour). The AST lint flags `os`, `environ` and
  similar after the fact; it is not a sandbox.
- If a provider call fails partway through a generation, the earlier
  successful calls in that generation are billed but not charged to the
  shipped `token_log.jsonl`. `call_usage.jsonl` and `spend_audit.py` count
  and price them.
- The shipped `spend.py` also bills the mock run in `runs/` at $0.10. Use
  `spend_audit.py` as the ledger.
