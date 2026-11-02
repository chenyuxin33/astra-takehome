# Q3 progress (factual state for resuming)

Last updated: 2026-11-02. The Gate A arms are frozen: Haiku with 4 candidates
against 8. The tooling is committed (`0706e4d`). Waiting for approval of the
first pair, A1/B1. No formal run has started.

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
| Gate A tooling | `formal_ab.sh`, `analyze_ab.py`; `test_ab.py` 59/59 (`0706e4d`) |

## Spend

| | |
|---|---|
| provider-reported usage | Haiku 2,307 tokens (1,209 / 1,098); Sonnet 5 3,423 tokens (1,375 / 2,048) |
| local estimated spend (`spend_audit.py`, `spend.py` rate table) | $0.0299 ($0.0067 Haiku + $0.0232 Sonnet) |
| provider-settled spend | **unknown, and it will stay unknown**: ASTRA provisioned the key, and it is not attached to an account the user can see, so there is no dashboard to check |
| paid calls made | 2 (`smoke_haiku_g1c1_r3`, `smoke_sonnet5_g1c1`) |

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

## Next action (needs a decision)

- **Approval for pair 1 only.** The user runs, in their own terminal from
  `q3_v3/` with the key set, `bash formal_ab.sh 1 1`. Expected cost $1.26,
  worst case $2.63.
- **Then the agent**, with the key unset, runs `analyze_ab.py --allow-partial`,
  re-estimates the remaining pairs, commits the artifacts, and stops before
  pair 2.
- **Sonnet.** The client is not modified for Sonnet. The truncation stays a
  documented failed smoke and a candidate for the finding.
- **Provider-settled cost** is unavailable; do not pass `--settled-usd`.
