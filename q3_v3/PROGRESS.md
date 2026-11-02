# Q3 progress (factual state for resuming)

Last updated: 2026-11-02, free phase complete plus the key-isolation fix
(`9a115e2`). The approved Haiku smoke `smoke_haiku_g1c1` failed before any
provider call: no key in the tool shell. It is preserved as a failed run.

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
| real estimated spend (`spend_audit.py`) | $0.00 |
| provider-settled spend | not recorded |
| paid calls made | none |

The shipped `spend.py` shows $0.10, which is the mock run billed at Haiku
rates. That is a known scaffold defect.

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

| run ID | status | provider calls | est $ | note |
|---|---|---|---|---|
| `smoke_haiku_g1c1` | error, before the first call | 0 | 0.00 | The `LLMClient` raised "No API key found": `OPENROUTER_API_KEY` was not in the agent's tool-shell environment. The run ID is consumed and preserved; `audits/smoke_haiku_g1c1__*.json` says FAIL. |

## Next action (pending approval)

A retry needs a **new** run ID, approved separately (e.g.
`smoke_haiku_g1c1_r2`), and a shell that actually holds the key: either the
user's own terminal, or the key made available to the agent's shell. The old
command below is kept for reference; do not reuse its run ID.

### Superseded

Run the Haiku smoke, 1 generation × 1 candidate:

```
cd q3_v3 && ../.venv/bin/python safe_run.py --client llm --generations 1 --candidates 1 --run-id smoke_haiku_g1c1
```

Upper bound $0.018. Then `audit_run.py runs/smoke_haiku_g1c1`, then
`spend_audit.py`, then compare with the dashboard.
