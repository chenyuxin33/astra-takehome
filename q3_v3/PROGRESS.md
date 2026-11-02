# Q3 progress (factual state for resuming)

Last updated: 2026-11-02, free phase complete plus the key-isolation fix
(`9a115e2`). The Haiku smoke succeeded as `smoke_haiku_g1c1_r3`, run by the
user in their own terminal. Stopped before Sonnet or any formal run.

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
| draft Gate A | `GATE_A_DRAFT.md` (Arm B not frozen) |

## Spend

| | |
|---|---|
| provider-reported usage | 2,307 tokens (1,209 in / 1,098 out), one Haiku call |
| local estimated spend (`spend_audit.py`, `spend.py` rate table) | $0.0067 |
| provider-settled spend | **unknown, and it will stay unknown**: ASTRA provisioned the key, and it is not attached to an account the user can see, so there is no dashboard to check |
| paid calls made | 1 (`smoke_haiku_g1c1_r3`) |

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

Smoke r3:
- **The interface works end to end.** The default slug
  `anthropic/claude-haiku-4.5` is available. The usage fields came back, and
  the user's report, `token_log` and `call_usage` all agree. The response held
  one complete code block plus trailing commentary and was not truncated
  (1,098 of 2,048 output tokens). The candidate compiled and was scored.
- **Haiku's candidate scored −0.0448**, worse than the seed (−0.0272). So
  `best.py` is the seed program, byte-identical to `tasks/ellipses.SEED`. One
  call says nothing about how well the optimizer works.
- **Cost:** about 37% of the $0.018 upper bound. One 12×4 run at this rate is
  roughly $0.32 before the prompt grows with three programs.

## Next action (needs a decision)

- **Provider-settled cost:** unavailable (see Spend). Do not wait for it, and
  do not pass `--settled-usd`.
- **Sonnet smoke (awaiting approval; not run):** one call to slug
  `anthropic/claude-sonnet-5`, run as `smoke_sonnet5_g1c1`.
  - **Source of the slug:** the scaffold's `spend.py` RATES and the
    `llm_client.py` docstring. It has not been checked against OpenRouter.
  - **Command:**
    `env -u EVO_REASONING EVO_MODEL=anthropic/claude-sonnet-5 ../.venv/bin/python safe_run.py --client llm --generations 1 --candidates 1 --run-id smoke_sonnet5_g1c1`
  - **Estimate:** about $0.013–0.023 at the `spend.py` rates of $2 / $10 per
    million tokens, which are unverified.
  - **Upper bound:** $0.0365.
  - **Guard:** $0.0067 + $0.0365 = $0.0432, under the $9.00 limit.
  - **Purpose:** confirm the slug, availability, output behaviour (a complete
    code block, no truncation at 2,048 tokens) and token usage before arm B is
    frozen.
- **Running it:** the agent's tool shell has no key, so paid runs are run by
  the user in their own terminal through `safe_run.py`. The agent then runs
  the audit and spend checks with `env -u OPENROUTER_API_KEY`.
