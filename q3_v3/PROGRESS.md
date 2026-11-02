# Q3 progress (factual state for resuming)

Last updated: 2026-11-02. Pairs 1 and 2 are done and committed (`54fdfbf`,
`0bd3e60`). Estimated spend is $2.4483; settled cost is unknown.
Waiting for approval of pair 3 only.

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
| Gate A tooling | `formal_ab.sh`, `analyze_ab.py`; `test_ab.py` 75/75 (`0706e4d`, amended `fc771e8`) |

## Spend

| | |
|---|---|
| provider-reported usage | smokes: Haiku 2,307, Sonnet 5 3,423; A1 181,404; B1 400,269; A2 200,652 (147,980 / 52,672); B2 401,812 (296,040 / 105,772) |
| local estimated spend (`spend_audit.py`, `spend.py` rate table) | $2.4483 (smokes $0.0299 + A1 $0.3719 + B1 $0.8102 + A2 $0.4113 + B2 $0.8249) |
| provider-settled spend | **unknown, and it will stay unknown**: ASTRA provisioned the key, and it is not attached to an account the user can see, so there is no dashboard to check |
| paid calls made | 290 (2 smokes + 48 + 96 + 48 + 96) |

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

## Gate A formal runs so far (interim; primary PENDING)

| run | calls | tokens in / out | est $ | cap use | PUBLIC | validation | audit |
|---|---|---|---|---|---|---|---|
| `A_haiku_c4_r1` | 48 | 133,776 / 47,628 | 0.3719 | 36% | −0.018818 | −0.019111 | PASS |
| `B_haiku_c8_r1` | 96 | 297,792 / 102,477 | 0.8102 | 80.1% | −0.014905 | −0.015428 | PASS |
| `A_haiku_c4_r2` | 48 | 147,980 / 52,672 | 0.4113 | 40.1% | −0.016598 | −0.016887 | PASS |
| `B_haiku_c8_r2` | 96 | 296,040 / 105,772 | 0.8249 | 80.4% | −0.015395 | −0.015812 | PASS |

- **Completion:** 4 of 4 attempted runs completed; there are no formal
  failures.
- **Logs agree.** For every run, the terminal, `token_log` and `call_usage`
  match call for call. No errors, no unlogged calls, no output at the
  2,048-token cap.
- **One invalid candidate (B2, generation 4).** The generated code produced a
  complex number and compared it with `>`. The shipped evaluator scored it
  −inf. That is optimizer behaviour, not a harness fault.
- **Survivor-conditioned secondary** (`analysis/ab_interim_pair2/`):
  B − A = +0.00256 on PUBLIC and +0.00238 on validation, with n = 2 per arm.
  p = 0.333 is the minimum attainable here, so this is not evidence. It was
  not used to decide whether to continue.
- **Token-cap headroom for B is stable:** about 98–100K below the 500K cap in
  both runs.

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

## Next action (needs a decision)

- **Approve pair 3 only.** In your terminal, with the key set, run
  `bash formal_ab.sh 3 3`. Expected about $1.21, worst case $2.63.
- **Then I** audit, reconcile, run the failure-aware interim analysis with
  the key unset, commit, and stop before pair 4.
- **Provider-settled cost** is unavailable; do not pass `--settled-usd`.
