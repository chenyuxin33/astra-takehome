# Q3 progress (factual state for resuming)

Last updated: 2026-11-02. Q3 is finalised and at Gate D: the report, finding,
review demo and Gate D audit are all committed, and the audit passes 43/43.
Waiting for approval to tag, push and package. Nothing has been tagged,
pushed or packaged.

## Hard rules in force

- No OpenRouter call without explicit user approval. Before asking, report
  the current spend, the estimated cost and the purpose.
- Do not edit `evo/budget.py` or any run, token or audit log.
- Q1 and Q2 are frozen.
- Do not modify the shipped `evo/loop.py`, `evo/llm_client.py`, `spend.py`,
  `tasks/ellipses.py` or `data.py` without approval at Gate B.
- Paid and mock runs go through `safe_run.py`, always with a new run ID.
- HELD_OUT: `import data` builds it in memory. No Q3 code we wrote reads it
  (`test_q3.py` enforces this). It may be used only at Gate C.

## Done (with evidence)

| item | evidence |
|---|---|
| seed registry, recorded before measurement | `splits.py` (100, 101, 200, 300, 400, 600; renoise 500–504) |
| tooling: wrapper, spend audit, run audit | `safe_run.py`, `spend_audit.py`, `audit_run.py`; `test_q3.py` 73/73 |
| key removed from the environment after client init (Gate B) | `9a115e2`; `test_q3.py` key-isolation block |
| incumbent diagnostic | `diagnostics/INCUMBENT_VERDICT.md`, `diagnostics/incumbent*/` |
| student V2, frozen at `bdbe031` | `student.py` sha256 `3f4115e6…`; `test_student.py` 16/16; `STUDENT_PROTOCOL.md` |
| student scores | validation −0.009805; PUBLIC −0.009607 (`diagnostics/student/`) |
| mock preflight | `runs/mock_preflight_01` (audit PASS), `audits/`, `diagnostics/mock_preflight_01/` |
| Gate A arms frozen, statistic definitions fixed | `GATE_A_DRAFT.md` (`2261ec1` definitions; final text in the next commit) |
| Gate C plan and selection rule | `GATE_C_PLAN.md` (`f0b64f0`). Selected `A_haiku_c4_r3` (best validation −0.012220) |
| frozen honest VAE | `frozen/honest_vae_k6_seed100.npz` sha256 `70e16d6c…`; reproduces the recorded scores bit-exactly (`245e2e7`) |
| PUBLIC race | `diagnostics/race_public/` (shipped `race.py`, all 10 champions, `c9c5e9b`) |
| Gate C tooling | `gatec_entries.py`, `gatec_manifest.py`, `evaluate_heldout.py`; `test_gatec.py` 29/29 (`e7a435f`) |
| frozen manifest | `heldout_manifest.json` sha256 `3617d462…` (`9460ad7`); tripwired preflight passes |
| Q3 report and finding | `report.md`, `finding.md` (`84275c4`) |
| review demo (CLAUDE.md §9) | `review_demo.py`; recorded run `review/final_20261102T111555Z` (32/32, 1.9 s, `8a424f9`) |
| Gate D audit | `gate_d_audit.py`; `diagnostics/gate_d/20261102T111733Z` 43/43 (an earlier 42/43 run, which flagged the scan's own regex, is preserved) |
| **Gate C held-out result** | `heldout/heldout_results.json` (`326e3ac`). Student −0.009691; selected champion −0.011648; honest VAE −0.014221; cached VAE −0.034619; oracle −0.009933 |
| Gate A tooling | `formal_ab.sh`, `analyze_ab.py`; `test_ab.py` 75/75 (`0706e4d`, amended `fc771e8`) |

## Spend

| | |
|---|---|
| provider-reported usage | smokes: Haiku 2,307, Sonnet 5 3,423; A1 181,404; B1 400,269; A2 200,652; B2 401,812; formal A 991,745 (734,020 / 257,725); formal B 1,944,920 (1,442,208 / 502,712); 720 formal calls |
| local estimated spend (`spend_audit.py`, `spend.py` rate table) | $4.8493 (smokes $0.0299 + formal $4.8193) |
| provider-settled spend | **unknown, and it will stay unknown**: ASTRA provisioned the key, and it is not attached to an account the user can see, so there is no dashboard to check |
| paid calls made | 722 (2 smokes + 5 × (48 + 96)) |

The shipped `spend.py` shows $0.10 in total, most of it the mock run billed
at Haiku rates. That is a known scaffold defect.

**Spend policy, given that settled cost cannot be observed:**
- Every dollar figure here is a local estimate: provider-reported tokens
  priced with the `spend.py` table. None of it is a settled charge, and none
  of it may be reported as one.
- The table's rates are unverified, so the estimate may be off in either
  direction.
- The conservative guard stays in force. `safe_run.py` refuses any llm run
  when estimated spend plus that run's worst-case upper bound would exceed
  $9.00. The remaining $1.00 of the $10 credit is margin for estimation error
  and for errored calls, whose billing is unknown.
- Plans are sized on upper bounds, not on expected cost.
- An "insufficient credit" error from the provider is a stop condition.

## Open limitations

- **Partial-generation API failure.** The shipped loop loses those usages from
  `token_log.jsonl`. They are recorded in `call_usage.jsonl` and priced by
  `spend_audit.py`. The per-run 500K cap does not count them. That cap cannot
  be fixed without editing the loop, and at about 200K per run it is far away.
- **Channel checks are a lint plus dynamic tests**, not a sandbox (see
  `audit_run.py`).
- **The cached VAE matches a retrain to 7e-15**, not bit-for-bit.

- **Key isolation is partial.** `safe_run.py` removes the key from
  `os.environ` and from the inherited C environment. It does not remove:
  - the OpenAI client's in-memory copy;
  - on macOS, the process's original environment block, which `ps -E -p <pid>`
    still shows (verified);
  - the key exported in the parent shell.
- **Champions can still see the key outside the wrapper.** `audit_run.py` and
  `race.py` run LLM-written champions with whatever environment they are
  started in. Run them with `env -u OPENROUTER_API_KEY`.

## Paid-run log

| run ID | who ran it | status | provider calls | tokens in / out | est $ | audit |
|---|---|---|---|---|---|---|
| `smoke_haiku_g1c1` | agent | error, before the first call: no key in the agent's tool shell | 0 | – | 0.00 | FAIL (no artifacts) |
| `smoke_haiku_g1c1_r2` | user | error, before the first call: same "No API key found" (08:23:14 UTC) | 0 | – | 0.00 | FAIL (no artifacts) |
| `smoke_haiku_g1c1_r3` | user, own terminal | success, exit 0 | 1 | 1,209 / 1,098 | 0.0067 | PASS; `audits/smoke_haiku_g1c1_r3__*.json` |

| `smoke_sonnet5_g1c1` | user, own terminal | success, exit 0, but valid 0/1 | 1 | 1,375 / 2,048 | 0.0232 | PASS (the champion is the seed); `audits/smoke_sonnet5_g1c1__*.json` |

Smoke r3 (Haiku): the interface works end to end. There was one complete
code block and no truncation. The candidate scored −0.0448, worse than the
seed, so `best.py` is the seed program.

Sonnet smoke:
- **Observed.** The slug `anthropic/claude-sonnet-5` exists. Output hit
  `MAX_TOKENS` = 2,048, but only 523 characters of visible text came back, cut
  mid-code with no closing fence. So there was no valid candidate.
- **Hypothesis (unverified).** Hidden reasoning tokens use up `max_tokens`.
  The shipped client discards any reasoning field.
- **Consequence.** Sonnet is not used as arm B (see `GATE_A_DRAFT.md`). It
  stays a candidate for the finding.

## Gate A formal runs (final; primary COMPLETE)

| run | calls | tokens in / out | est $ | cap use | PUBLIC | validation | audit |
|---|---|---|---|---|---|---|---|
| `A_haiku_c4_r1` | 48 | 133,776 / 47,628 | 0.3719 | 36% | −0.018818 | −0.019111 | PASS |
| `B_haiku_c8_r1` | 96 | 297,792 / 102,477 | 0.8102 | 80.1% | −0.014905 | −0.015428 | PASS |
| `A_haiku_c4_r2` | 48 | 147,980 / 52,672 | 0.4113 | 40.1% | −0.016598 | −0.016887 | PASS |
| `B_haiku_c8_r2` | 96 | 296,040 / 105,772 | 0.8249 | 80.4% | −0.015395 | −0.015812 | PASS |
| `A_haiku_c4_r3` | 48 | 164,124 / 57,899 | 0.4536 | 44.4% | −0.012362 | −0.012220 | PASS |
| `B_haiku_c8_r3` | 96 | 282,000 / 98,943 | 0.7767 | 76.2% | −0.013005 | −0.013074 | PASS |
| `A_haiku_c4_r4` | 48 | 154,268 / 53,333 | 0.4209 | 41.5% | −0.019444 | −0.019873 | PASS |
| `B_haiku_c8_r4` | 96 | 274,128 / 95,120 | 0.7497 | 73.8% | −0.013498 | −0.013881 | PASS |
| `A_haiku_c4_r5` | 48 | 133,872 / 46,193 | 0.3648 | 36.0% | −0.018213 | −0.018977 | PASS |
| `B_haiku_c8_r5` | 96 | 292,248 / 100,400 | 0.7942 | 78.5% | −0.019945 | −0.020520 | PASS |

- **Completion:** 10 of 10 runs completed; there are no formal failures.
- **Logs agree.** For every run, the terminal, `token_log` and `call_usage`
  match call for call. No errors, no unlogged calls, no output at the
  2,048-token cap.
- **Final result** (`analysis/ab_final/`, `GATE_A_DRAFT.md` "Final result"):
  - medians: A −0.018213, B −0.014905;
  - B − A: median +0.003307, mean +0.001737;
  - exact permutation p = 86/252 = 0.341;
  - bootstrap 95% CI [−0.0030, +0.0058];
  - validation agrees (p = 0.405).

  Not distinguishable at n = 5. The best run is A3 (−0.012362) and the worst
  is B5 (−0.019945). B costs about 1.96× A per run. The statistics were
  recomputed independently from the audit files.
- **Rejected responses: 4 of 720, all in B.** None affected a champion. See
  `diagnostics/rejected_candidates_final/`.
- **Token-cap headroom for B:** B used 369K–402K tokens, between 98K and
  131K below the 500K cap. No run was exhausted.

## Observation preserved: multi-block responses and the shipped `extract_code`

The shipped `evo/loop.py::extract_code` takes the first fenced code block of a
response.
- **Rate:** in 2 of 720 formal responses (both in `B_haiku_c8_r3`,
  sequences 29 and 48), Haiku put a one-line snippet first, for example
  `p = (1.0 - rho) * …`, and the full program second. The extracted snippet
  failed at module level with `NameError: rho`, so the loop dropped the
  candidate.
- **Effect so far:** the full programs would have scored −0.0378 and −0.0236
  on PUBLIC. Neither would have beaten its run's champion (−0.0130).
- **Not changed:** the shipped loop stays as it is, and the formal runs
  measure it as it is.
- **Evidence:** `diagnostics/rejected_candidates/` (after pair 4),
  `diagnostics/rejected_candidates_final/` (all 10 runs), and the script
  `rejected_candidates.py`.
- **Use:** it is a candidate for the Q3 finding. Any probe of it is optional
  and needs separate approval.

## Gate A Amendment 1 (adopted before pair 2; supersedes the proposal at `9906a41`)

- **A formal failure is an outcome of its arm.** That covers
  `budget_exhausted`, `no_champion`, `error`, and an audit verdict of FAIL or
  INVALID. It is preserved and reported, and never excluded silently, rerun
  or replaced.
- **Any failure makes the primary numeric comparison INCOMPLETE.** The
  analysis then reports completion and failure counts and rates per arm.
- **Completed-only statistics** are labelled "survivor-conditioned
  secondary".
- **A failed run's last-completed-generation best** is exploratory only,
  never a champion.
- **Text:** `GATE_A_DRAFT.md` (`4782286`). **Code and tests:** `fc771e8`.

## Next action (Gate D: needs approval; nothing done yet)

- **The author fills in** the `Time spent` line in `report.md`. It is a
  placeholder now.
- **Proposed tag:** `git tag q3-first-result 5da1178`. That commit holds the
  first committed working Q3 result: the frozen student scored at PUBLIC
  −0.009607. The alternative is `54fdfbf`, the first loop champion.
- **Proposed push:** `git push origin main`, then
  `git push origin q3-first-result`.
- **Proposed packaging:**
  1. `../.venv/bin/python q2_backprop_neat/test_packaging.py` (from the repo
     root);
  2. `bash package_submission.sh`;
  3. check the tarball's size and contents;
  4. deliver it by file-sharing link, not email.
- **Provider-settled cost** is unavailable; do not pass `--settled-usd`.
